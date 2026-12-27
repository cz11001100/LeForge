"""Audit the paired pilot offline, without a learned policy, training or a second expert."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

if sys.platform.startswith("linux"):
    os.environ.setdefault("MUJOCO_GL", "egl")

import av
import cv2
import mujoco
import numpy as np
import pyarrow.parquet as pq
import torch
from check_grasp import SCENE, episode
from check_scene import load_scene
from collect_grasp import clean_hold
from leforge.grasp_task import (
    LIFT_CAMERAS,
    TASKS,
    checkpoint_task_inputs,
    task_feature,
    task_values,
)
from leforge.sim_runtime import DEFAULT_TABLETOP_CAMERAS, sim_scene_kwargs
from lerobot.datasets import LeRobotDataset
from lerobot.policies.act.configuration_act import ACTConfig
from lerobot.policies.act.processor_act import make_act_pre_post_processors
from lerobot.policies.utils import build_inference_frame
from lerobot.utils.constants import ACTION, IMAGENET_STATS, OBS_ENV_STATE, OBS_STATE
from lerobot.utils.feature_utils import dataset_to_policy_features
from pilot_three_camera import (
    FPS,
    HOLD_SECONDS,
    REPO_ID,
    dump,
    require,
    source_hashes,
    thumbnail,
)


def verify_rows(ds, idx, row, refs):
    info = ds.meta.episodes[idx]
    n = row["frames"]
    start, stop = info["dataset_from_index"], info["dataset_to_index"]
    require(
        stop - start == info["length"] == n and info["tasks"] == [row["task"]],
        "Invalid episode",
    )
    data = pq.read_table(
        ds.root / ds.meta.get_data_file_path(idx), filters=[("episode_index", "=", idx)]
    )
    values = {key: np.asarray(data[key].to_pylist()) for key in data.column_names}
    np.testing.assert_array_equal(values["frame_index"], np.arange(n))
    np.testing.assert_array_equal(values["index"], np.arange(start, stop))
    np.testing.assert_array_equal(
        values["task_index"], np.full(n, ds.meta.get_task_index(row["task"]))
    )
    code = list(task_values(row["task"]).values())
    np.testing.assert_array_equal(values[OBS_ENV_STATE], np.tile(code, (n, 1)))
    np.testing.assert_allclose(
        values["timestamp"], np.arange(n) / FPS, rtol=0, atol=1e-6
    )
    np.testing.assert_allclose(values["timestamp"], refs["times"], rtol=0, atol=1e-6)
    for key, name in ((ACTION, "actions"), (OBS_STATE, "states")):
        np.testing.assert_array_equal(values[key], refs[name])
        require(np.isfinite(values[key]).all(), "Non-finite trajectory")
    return values


def check_alignment(decoded, raw):
    """Compare moving RGB thumbnails to their source and to the two adjacent source frames."""
    x, y = decoded.astype(np.int16), raw.astype(np.int16)
    require(x.shape == y.shape and len(x) >= 3, "Video length mismatch")
    mae = [float(np.abs(x[1:-1] - v).mean()) for v in (y[:-2], y[1:-1], y[2:])]
    require(
        mae[1] < min(mae[0], mae[2]), f"Possible time or channel mismatch, errors {mae}"
    )
    return mae


def verify_video(ds, idx, name, raw, samples):
    key = f"observation.images.{name}"
    path = ds.root / ds.meta.get_video_file_path(idx, key)
    ep = ds.meta.episodes[idx]
    start, end = (ep[f"videos/{key}/{x}_timestamp"] for x in ("from", "to"))
    require(abs(end - start - len(raw) / FPS) < 1e-5, "Incorrect video span")
    thumbs = []
    with av.open(str(path)) as video:
        stream = video.streams.video[0]
        stream.thread_count = 1
        for frame in video.decode(stream):
            t = float(frame.pts * frame.time_base)
            if t < start - 0.5 / FPS or t >= end - 0.5 / FPS:
                continue
            require(
                abs(t - start - len(thumbs) / FPS) < 1e-5, f"Video PTS mismatch {name}"
            )
            rgb = frame.to_ndarray(format="rgb24")
            require(
                rgb.shape == (480, 640, 3) and rgb.any(), "Blank or malformed frame"
            )
            if len(thumbs) in samples:
                reader_rgb = samples[len(thumbs)][key].permute(1, 2, 0).numpy()
                np.testing.assert_allclose(reader_rgb * 255, rgb, rtol=0, atol=1e-4)
            thumbs.append(thumbnail(rgb))
    decoded = np.stack(thumbs)
    return {
        "frames": len(decoded),
        "mae_previous_same_next": check_alignment(decoded, raw),
        "file": str(path.relative_to(ds.root)),
        "from_s": start,
        "to_s": end,
    }


def audit_normalization(config, stats, batch):
    """Exercise ACT's default processors on this dataset before any network training."""
    stats = dict(stats)
    for key in config.image_features:
        stats[key] = IMAGENET_STATS
    pre, post = make_act_pre_post_processors(config, dataset_stats=stats)
    normalized = pre(dict(batch))
    for key in (OBS_STATE, ACTION):
        raw = batch[key]
        mean = torch.as_tensor(stats[key]["mean"], dtype=raw.dtype)
        std = torch.as_tensor(stats[key]["std"], dtype=raw.dtype)
        require(torch.isfinite(std).all() and (std > 0).all(), f"Degenerate {key}")
        torch.testing.assert_close(normalized[key], (raw - mean) / (std + 1e-8))
    torch.testing.assert_close(
        normalized[OBS_ENV_STATE], batch[OBS_ENV_STATE], rtol=0, atol=0
    )
    for key in config.image_features:
        if key in batch:
            mean, std = (torch.tensor(IMAGENET_STATS[k]) for k in ("mean", "std"))
            torch.testing.assert_close(
                normalized[key], (batch[key] - mean) / (std + 1e-8)
            )
    recovered = post(normalized[ACTION])
    torch.testing.assert_close(recovered, batch[ACTION], atol=3e-5, rtol=0)
    return float((recovered - batch[ACTION]).abs().max())


def check_policy_input(ds, config, root, task, sample, cameras):
    """Run the real LeRobot training reader and live observation adapter, without loading weights."""
    kwargs = sim_scene_kwargs(instruction=task)
    inputs = checkpoint_task_inputs(root, config, kwargs, task)
    require(kwargs["cameras"] == cameras, "Checkpoint camera mismatch")
    require(inputs and sample["task"] == task, "Missing or mismatched instruction")
    raw = dict(
        zip(ds.features[OBS_STATE]["names"], sample[OBS_STATE].numpy(), strict=True)
    )
    for key in config.image_features:
        raw[key.split(".")[-1]] = (
            (sample[key].permute(1, 2, 0) * 255).round().byte().numpy()
        )
    frame = build_inference_frame(
        {**raw, **inputs}, torch.device("cpu"), ds.features, task=task
    )
    for key, feature in config.input_features.items():
        require(
            tuple(sample[key].shape) == tuple(feature.shape), f"Shape mismatch {key}"
        )
        torch.testing.assert_close(sample[key], frame[key][0], atol=0, rtol=0)
    audit_normalization(
        config,
        ds.meta.stats,
        {**{k: frame[k] for k in config.input_features}, ACTION: sample[ACTION][None]},
    )


def visibility(world, camera, target):
    """Count visible pixels offline using a separate segmentation render, never a policy input."""
    r = world.renderer
    r.enable_segmentation_rendering()
    try:
        r.update_scene(world.data, camera=camera)
        seg = r.render()
    finally:
        r.disable_segmentation_rendering()
    geoms = np.flatnonzero(world.model.geom_bodyid == world.ball_bodies[target])
    mask = (seg[:, :, 1] == mujoco.mjtObj.mjOBJ_GEOM) & np.isin(seg[:, :, 0], geoms)
    # Compare the sphere's angular extent to the camera frustum. Zero pixels
    # alone cannot distinguish an obstructed ball from one above the frame.
    cam = world.data.cam(camera)
    delta = world.data.xpos[world.ball_bodies[target]] - cam.xpos
    x, y, z = cam.xmat.reshape(3, 3).T @ delta
    vertical = np.deg2rad(float(world.model.camera(camera).fovy[0])) / 2
    horizontal = np.arctan(np.tan(vertical) * mask.shape[1] / mask.shape[0])
    margins = []
    for coord, half_fov in ((x, horizontal), (y, vertical)):
        angle = np.arctan2(abs(coord), -z)
        extent = np.arcsin(min(world.ball_radius / np.hypot(coord, z), 1.0))
        margins.append(half_fov - angle + extent)
    return {
        "pixels": int(mask.sum()),
        "border": bool(mask[[0, -1]].any() or mask[:, [0, -1]].any()),
        "outside_fov": bool(min(margins) < 0),
    }


class Replay:
    phase = "replay"

    def __init__(self, env, refs, rows, row, cameras):
        self.cameras = cameras
        self.env, self.refs, self.rows = env, refs, rows
        steps = np.asarray(refs["phase"])
        self.snapshots = {
            int(np.flatnonzero(steps == name)[0]): str(name)
            for name in np.unique(steps)
        }
        self.snapshots[int(row["metrics"]["gripper_ball_first_contact_step"])] = (
            "first_contact"
        )
        self.samples = {}

    def reset(self):
        for key in ("qpos", "qvel", "ctrl"):
            np.testing.assert_array_equal(
                getattr(self.env._world.data, key), self.refs[key]
            )

    def act(self):
        i = self.env._steps
        w = self.env._world
        actions = self.rows[ACTION]
        if i < len(actions):
            np.testing.assert_array_equal(w.joint_state(), self.rows[OBS_STATE][i])
            if i in self.snapshots:
                views = {}
                for name, camera in self.cameras.items():
                    rgb = w.render(camera)
                    require(
                        hashlib.sha256(rgb).hexdigest() == self.refs["sha_" + name][i],
                        f"Re-render mismatch {name} frame {i}",
                    )
                    views[name] = visibility(w, camera, self.env._target_ball)
                self.samples[self.snapshots[i]] = {"frame": i, "views": views}
            return actions[i]
        if i == len(actions):
            np.testing.assert_array_equal(w.joint_state(), self.refs["final"])
            require(
                self.env._grasp_steps == int(FPS * HOLD_SECONDS),
                "Original capture not reproduced",
            )
        # No action interpolation. Only the extension beyond the recorded frames uses the last target.
        return actions[-1]


def replay(scene, refs, values, row, cameras):
    env = scene.SO101Env(
        cameras={},
        instruction=row["task"],
        randomize=row["randomize"],
        grasp_hold_seconds=20,
        grasp_assist=False,
        action_smooth=0,
        episode_length=880,
    )
    try:
        player = Replay(env, refs, values, row, cameras)
        result = episode(env, player, row["seed"])
        result["snapshots"] = player.samples
        result["strict"] = bool(
            clean_hold(result) and not result["metrics"]["other_ball_contact_steps"]
        )
        result["extra_steps"] = result["steps"] - row["frames"]
        return result
    finally:
        env.close()


def verify(root):
    torch.set_num_threads(1)
    cv2.setNumThreads(1)
    manifest = json.loads((root / "manifest.json").read_text())
    require(manifest["mujoco"] == mujoco.__version__, "MuJoCo version drift")
    sources = source_hashes()
    changed = [k for k, sha in manifest["sha256"].items() if sources.get(k) != sha]
    for key in changed:
        archived = root / "recorded-sources" / Path(key).name
        require(
            archived.is_file()
            and hashlib.sha256(archived.read_bytes()).hexdigest()
            == manifest["sha256"][key],
            f"Missing original source for {key}",
        )
        print(f"Rechecking recorded behavior on changed source: {key}")
    cameras = manifest["camera_map"]
    require(
        not manifest["grasp_assist"]
        and cameras in (DEFAULT_TABLETOP_CAMERAS, LIFT_CAMERAS),
        "Setup drift",
    )
    rows = manifest["episodes"]
    require(
        [r["task"] for r in rows] == list(TASKS)
        and rows[0]["seed"] == rows[1]["seed"]
        and rows[0]["initial_rgb_sha256"] == rows[1]["initial_rgb_sha256"],
        "Expected paired red/blue resets",
    )
    ds = LeRobotDataset(
        repo_id=REPO_ID, root=root / "dataset", video_backend="pyav", return_uint8=False
    )
    require(
        ds.fps == FPS
        and ds.meta.total_episodes == 2
        and len(ds) == sum(r["frames"] for r in rows),
        "Dataset length",
    )
    require(
        ds.features[OBS_ENV_STATE]["names"] == task_feature()["names"],
        "Target order mismatch",
    )
    features = dataset_to_policy_features(ds.features)
    config = ACTConfig(
        input_features={k: v for k, v in features.items() if k != ACTION},
        output_features={ACTION: features[ACTION]},
        device="cpu",
    )
    config.validate_features()
    scene = load_scene(SCENE)
    reports = []
    for idx, row in enumerate(rows):
        with np.load(root / f"episode-{idx}/reference.npz") as refs:
            values = verify_rows(ds, idx, row, refs)
            n = len(values[ACTION])
            samples = {i: ds[int(values["index"][i])] for i in (0, n // 2, n - 1)}
            videos = {
                name: verify_video(ds, idx, name, refs[name], samples)
                for name in cameras
            }
            for i, sample in samples.items():
                np.testing.assert_array_equal(
                    sample[OBS_STATE].numpy(), refs["states"][i]
                )
                np.testing.assert_array_equal(
                    sample[ACTION].numpy(), refs["actions"][i]
                )
                check_policy_input(ds, config, root, row["task"], sample, cameras)
            error = audit_normalization(
                config,
                ds.meta.stats,
                {
                    k: torch.tensor(values[k], dtype=torch.float32)
                    for k in (OBS_STATE, OBS_ENV_STATE, ACTION)
                },
            )
            outcome = replay(scene, refs, values, row, cameras)
            reports.append(
                {
                    "task": row["task"],
                    "seed": row["seed"],
                    "frames": row["frames"],
                    "video": videos,
                    "max_action_roundtrip_error": error,
                    "replay": outcome,
                }
            )
            print(
                row["task"],
                row["frames"],
                outcome["outcome"],
                outcome["strict"],
                flush=True,
            )
    report = {
        "changed_sources": changed,
        "replay_sha256": sources,
        "episodes": reports,
        "act_inputs": {k: list(v.shape) for k, v in config.input_features.items()},
        "dataset_bytes": sum(
            f.stat().st_size for f in ds.root.rglob("*") if f.is_file()
        ),
        "video_bytes": sum(f.stat().st_size for f in ds.root.rglob("*.mp4")),
    }
    dump(root / "verification.json", report)
    return all(r["replay"]["strict"] for r in reports)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    raise SystemExit(0 if verify(parser.parse_args().root.resolve()) else 1)
