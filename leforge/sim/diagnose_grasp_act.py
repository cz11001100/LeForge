"""Paired red-ball diagnostics for three-camera ACT and the top-RGB baseline.

All trials use check_grasp.episode; rendering only on inference steps is
equivalent to rendering at every step for this fixed, noise-free camera rig.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

from check_grasp import SCENE, episode
from check_scene import load_scene
from compare_grasp_act import Trial

CAMERAS = {"side": "front", "up": "top", "wrist": "wrist_cam"}


class ImageACT:
    def __init__(self, path, device):
        from lerobot.policies.act.configuration_act import ACTConfig
        from lerobot.policies.act.modeling_act import ACTPolicy
        from lerobot.policies.factory import make_pre_post_processors

        cfg = ACTConfig.from_pretrained(path)
        cfg.device = device
        cfg.pretrained_backbone_weights = (
            None  # Entire model comes from the local checkpoint.
        )
        if set(cfg.image_features) != {"observation.images." + k for k in CAMERAS}:
            raise ValueError("Expected up, side and wrist cameras")
        self.model = ACTPolicy.from_pretrained(path, config=cfg).eval()
        self.pre, self.post = make_pre_post_processors(
            cfg, path, preprocessor_overrides={"device_processor": {"device": device}}
        )

    def predict(self, state, frames):
        import torch

        obs = {"observation.state": torch.from_numpy(state)}
        for name, frame in frames.items():
            rgb = torch.from_numpy(frame).permute(2, 0, 1).float() / 255
            obs["observation.images." + name] = rgb
        with torch.inference_mode():
            chunk = self.model.predict_action_chunk(self.pre(obs))
            return self.post(chunk)[0].cpu().numpy()


class Replan:
    phase = "running"

    def __init__(self, env, policy, period):
        if not 1 <= period <= policy.model.config.chunk_size:
            raise ValueError("Invalid replan period")
        self.env, self.policy, self.period = env, policy, period

    def reset(self):
        self.policy.model.reset()
        self.index = self.period
        self.joints = self.env._world.joint_state()

    def act(self):
        if self.index == self.period:
            rgb = {key: self.env.render(name) for key, name in CAMERAS.items()}
            if not self.env._steps:
                self.image = rgb["up"]
            self.chunk = self.policy.predict(self.env._world.joint_state(), rgb)
            self.index = 0
        self.index += 1
        return self.chunk[self.index - 1].copy()


def compare(args):
    import mujoco
    from leforge.grasp_act import GraspACT
    from leforge.sim_expert_teleop import SimGraspExpert

    if args.reference:
        meta = json.loads((args.reference / "grasp_act.json").read_text())
        if set(meta["training_seeds"]).intersection(
            range(args.seed, args.seed + args.episodes)
        ):
            raise ValueError("Evaluation seeds overlap reference training")
    scene = load_scene(SCENE)
    env = scene.SO101Env(
        cameras={},
        instruction="grasp the red ball",
        randomize={"joints": 0.0},
        grasp_hold_seconds=10,
        episode_length=580,
        grasp_assist=False,
        action_smooth=0,
    )
    rows, initial, summary = [], {}, {}

    def run(name, actor):
        if name in summary:
            raise ValueError(f"Duplicate controller label: {name}")
        counts = Counter()
        for seed in range(args.seed, args.seed + args.episodes):
            result = episode(env, actor, seed)
            key = (
                result["positions_cm"],
                actor.joints.tolist(),
                hashlib.sha256(actor.image.tobytes()).hexdigest(),
            )
            if initial.setdefault(seed, key) != key:
                raise RuntimeError(f"Reset mismatch on {seed}")
            rows.append({"controller": name, "rgb_sha256": key[2], **result})
            counts[result["outcome"]] += 1
        summary[name] = dict(counts)
        print(name, summary[name], flush=True)

    try:
        if args.reference:
            run("expert", Trial(env, SimGraspExpert(env), learned=False))
            run("feature_act", Trial(env, GraspACT(args.reference), learned=True))
        for model in args.model:
            policy = ImageACT(model, args.device)
            for n in args.replan:
                run(f"{model.parent.name}/{model.name}@{n}", Replan(env, policy, n))
            del policy
    finally:
        env.close()
    return {
        "mujoco": mujoco.__version__,
        "hold_seconds": 10,
        "device": args.device,
        "grasp_assist": False,
        "action_smooth": 0,
        "joint_noise": 0,
        "summary": summary,
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, nargs="+", required=True)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--replan", type=int, nargs="+", default=[10])
    parser.add_argument("--seed", type=int, default=2000)
    parser.add_argument("--episodes", type=int, default=30)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists() or args.episodes < 1 or args.seed < 0:
        parser.error("Use a new output path and a valid seed range")
    if sys.platform.startswith("linux"):
        os.environ.setdefault("MUJOCO_GL", "egl")
    report = compare(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
