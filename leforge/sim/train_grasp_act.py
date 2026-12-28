"""Train a local, feature-conditioned LeRobot ACT on unassisted RGB demonstrations."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import torch
from collect_grasp import observation_side, verified_rows
from leforge.grasp_act import N_POSES, pair_features, pose_features, target_features
from lerobot.configs.types import FeatureType, PolicyFeature
from lerobot.policies.act.configuration_act import ACTConfig
from lerobot.policies.act.modeling_act import ACTPolicy
from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_STATE


def fit_classifier(pairs, labels):
    """Learn the discrete approach from demonstrations, never from eval seeds."""
    x = torch.from_numpy(np.stack(pairs))
    y = torch.tensor(labels, dtype=torch.long) - 1
    net = torch.nn.Sequential(
        torch.nn.Linear(3, 32),
        torch.nn.Tanh(),
        torch.nn.Linear(32, 32),
        torch.nn.Tanh(),
        torch.nn.Linear(32, N_POSES),
    )
    opt = torch.optim.AdamW(net.parameters(), lr=0.01, weight_decay=0.001)
    for _ in range(1200):
        loss = torch.nn.functional.cross_entropy(net(x), y)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
    return [
        [layer.weight.detach().tolist(), layer.bias.detach().tolist()]
        for layer in net
        if isinstance(layer, torch.nn.Linear)
    ]


def yaw_weights(state, action):
    """Pan augmentation tapers off during approach, even when the wrist rolls back."""
    peak = int(np.argmax(np.abs(action[:, 4] - state[0, 4])))
    approach_roll = action[peak, 4]
    span = state[0, 4] - approach_roll
    if abs(span) < 1:
        raise ValueError("Expected a rotating wrist approach")
    weights = (
        np.column_stack((state[:, 4] - approach_roll, action[:, 4] - approach_roll))
        / span
    )
    if action[-1, 4] != approach_roll:
        weights[peak + 1 :] = 0
    return weights


def samples(root: Path, chunk: int):
    raw = (root / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    states, features, actions, starts = [], [], [], []
    rotation_weights = []
    neighbor_aware = None
    offset = 0
    poses = any(r.get("pose_id", 0) > 0 and "file" in r for r in manifest["rows"])
    radius = manifest["layout"]["balls"]["radius_cm"] / 100
    # Long-reach demonstrations include an extra wrist turn during lift.
    # Legacy policies keep the original 192-step encoding and window cutoff.
    turning = any(p.get("lift_flex_deg") for p in manifest.get("far_poses", []))
    open_space = bool(manifest.get("open_space"))
    forward_grasps = bool(manifest.get("forward_grasps"))
    extended = bool(manifest.get("extended"))
    if extended and (not poses or open_space or forward_grasps or not turning):
        raise ValueError("Expected a standalone extended reach dataset")
    if open_space and (poses or not turning):
        raise ValueError("Expected separated targets and a turning wrist")
    motion_steps = 224 if turning and (poses or open_space) else 192
    pairs, labels = [], []
    for row in verified_rows(manifest):
        with np.load(root / row["file"]) as demo:
            state, action = demo["state"], demo["action"]
            side = observation_side(demo)
            has_side = side is not None
            if neighbor_aware is not None and neighbor_aware != has_side:
                raise ValueError("Mixed observation formats")
            neighbor_aware = has_side
            pose_id = 0
            extra = None
            if poses:
                if not has_side or "pose_id" not in demo or "neighbor_xy" not in demo:
                    raise ValueError("Missing pose supervision or visual observation")
                pose_id = demo["pose_id"].item()
                if type(pose_id) is not int or pose_id != row["pose_id"]:
                    raise ValueError("Invalid pose supervision")
                pair = pair_features(
                    demo["xy"], demo["neighbor_xy"], radius, extended=extended
                )
                if extended and pose_id not in (1, 4):
                    raise ValueError("Invalid extended reach pose")
                side, extra = pose_features(side, pair, pose_id)
                if pair is not None:
                    pairs.append(pair)
                    labels.append(pose_id)
            yaw, env = target_features(
                demo["xy"],
                np.arange(len(action)),
                side,
                extra,
                motion_steps=motion_steps,
            )
        if (
            state.shape != action.shape
            or state.shape != (row["steps"], 6)
            or len(action) < chunk
        ):
            raise ValueError(f"Invalid trajectories: {row['file']}")
        if side == 1:
            # Express both wrist directions in the same signed coordinates.
            action[:, 4] *= -1
            state[:, 4] *= -1
        state[:, 0] -= yaw
        action[:, 0] -= yaw
        # The recorded approach turns pan and wrist roll synchronously.
        # A change in target bearing affects the initial relative yaw, then
        # fades with the remaining wrist rotation. No interpolation across
        # episodes or alteration of the recorded data on disk.
        rotation_weights.append(yaw_weights(state, action))
        states.append(state)
        actions.append(action)
        features.append(env)
        # Skip redundant tail windows. Each chunk must fit within one episode.
        windows = offset + np.arange(min(len(action) - chunk + 1, motion_steps + 1))
        # Sample rare fallback poses and ordinary reverse grasps more often.
        # Keep the dataset, normalization and evaluation unweighted.
        repeats = (1, 1, 1, 2, 4, 8)[pose_id] if pose_id else (4 if side == 1 else 1)
        if forward_grasps or extended:
            repeats = 1
        starts.append(np.tile(windows, repeats))
        offset += len(action)
    if offset != manifest["frames"] or len(states) != manifest["accepted"]:
        raise ValueError("Demonstration manifest length mismatch")
    if not states:
        raise ValueError("No successful demonstrations")
    state, action = np.concatenate(states), np.concatenate(actions)
    if not np.isfinite(state).all() or not np.isfinite(action).all():
        raise ValueError("Non-finite samples")
    mean = action.mean(axis=0, dtype=np.float64).astype(np.float32)
    scale = action.std(axis=0, dtype=np.float64).clip(min=1).astype(np.float32)
    meta = {
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "training_seeds": sorted({r["seed"] for r in manifest["rows"]}),
        "neighbor_aware": neighbor_aware,
        "motion_steps": motion_steps,
        "open_space": open_space,
        "forward_grasps": forward_grasps,
        "extended": extended,
        "episodes": len(states),
        "frames": offset,
        "fps": manifest["fps"],
        "camera": manifest["layout"]["cameras"]["top"],
        "radius_m": radius,
        "mean": mean.tolist(),
        "scale": scale.tolist(),
    }
    if poses:
        meta["pose_classifier"] = fit_classifier(pairs, labels)
        meta["pose_counts"] = np.bincount(labels, minlength=N_POSES + 1).tolist()
        meta["pose_counts"][0] = len(states) - len(labels)
    return (
        meta,
        (state - mean) / scale,
        np.concatenate(features),
        (action - mean) / scale,
        np.concatenate(starts),
        np.concatenate(rotation_weights) / scale[0],
    )


def train(args):
    torch.manual_seed(args.seed)
    device = args.device
    chunk_size = 12
    meta, *arrays = samples(args.data, chunk_size)
    cfg = ACTConfig(
        input_features={
            OBS_STATE: PolicyFeature(FeatureType.STATE, (6,)),
            OBS_ENV_STATE: PolicyFeature(FeatureType.ENV, (arrays[1].shape[1],)),
        },
        output_features={ACTION: PolicyFeature(FeatureType.ACTION, (6,))},
        device=device,
        push_to_hub=False,
        pretrained_backbone_weights=None,
        use_vae=False,
        dim_model=96,
        dim_feedforward=384,
        n_heads=4,
        n_encoder_layers=2,
        n_decoder_layers=1,
        chunk_size=chunk_size,
        n_action_steps=1,
        temporal_ensemble_coeff=0.01,
        dropout=0.0,
        feedforward_activation="gelu",
    )
    policy = ACTPolicy(cfg).to(device).train()
    args.out.mkdir(parents=True, exist_ok=False)
    state, env, action, valid, rotation = [
        torch.as_tensor(x, device=device) for x in arrays
    ]
    steps = torch.arange(cfg.chunk_size, device=device)
    opt = torch.optim.AdamW(
        policy.parameters(), lr=args.lr, weight_decay=1e-4, fused=device == "cuda"
    )
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(
        opt, args.steps, eta_min=args.lr / 100
    )
    start = time.monotonic()
    running = torch.zeros((), device=device)
    last = 0
    print(f"{meta['episodes']} episodes, {len(valid)} windows, {device}", flush=True)
    with (args.out / "loss.jsonl").open("w", encoding="utf-8") as log:
        for i in range(1, args.steps + 1):
            idx = valid[torch.randint(len(valid), (args.batch_size,), device=device)]
            window = idx[:, None] + steps
            joints = state[idx]
            target = action[window]
            if args.yaw_range:
                delta = (
                    2 * torch.rand(args.batch_size, device=device) - 1
                ) * args.yaw_range
                joints[:, 0] += delta * rotation[idx, 0]
                target[:, :, 0] += delta[:, None] * rotation[window, 1]
            obs = {
                OBS_STATE: joints + args.noise * torch.randn_like(joints),
                OBS_ENV_STATE: env[idx],
            }
            # All sampled chunks are complete. Keep the unmasked L1 loss on-device.
            pred = policy.model(obs)[0]
            loss = (pred - target).abs().mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(policy.parameters(), 1.0)
            opt.step()
            schedule.step()
            running += loss.detach()
            if i % 500 == 0 or i == args.steps:
                record = {
                    "step": i,
                    "mae": running.item() / (i - last),
                    "seconds": round(time.monotonic() - start, 1),
                }
                print(json.dumps(record, allow_nan=False), file=log, flush=True)
                print(record, flush=True)
                running.zero_()
                last = i
    meta.update(
        yaw_range=args.yaw_range,
        steps=args.steps,
        lr=args.lr,
        noise=args.noise,
        batch_size=args.batch_size,
        seed=args.seed,
    )
    policy.save_pretrained(args.out)
    (args.out / "grasp_act.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=20000)
    parser.add_argument("--batch-size", type=int, default=192)
    parser.add_argument(
        "--yaw-range",
        type=float,
        default=35.0,
        help="training yaw augmentation in degrees",
    )
    parser.add_argument("--noise", type=float, default=0.045)
    parser.add_argument("--lr", type=float, default=0.0006)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--device",
        choices=["cuda", "cpu"],
        default="cuda" if torch.cuda.is_available() else "cpu",
    )
    args = parser.parse_args()
    if (
        min(args.steps, args.batch_size, args.lr) <= 0
        or min(args.noise, args.yaw_range) < 0
    ):
        parser.error("Invalid training parameters")
    if args.device == "cuda":
        torch.set_num_threads(1)  # Small CPU classifier before GPU ACT training.
    train(args)
