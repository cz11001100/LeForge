"""Export the measured joints, absolute commands and RGB-derived targets to LeRobot v3."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from collect_grasp import observation_side, verified_rows
from leforge.keyboard_ee import SO101_MOTOR_NAMES
from lerobot.datasets import LeRobotDataset
from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_STATE


def export(data: Path, out: Path):
    if out.exists():
        raise FileExistsError(out)
    manifest = json.loads((data / "manifest.json").read_text(encoding="utf-8"))
    names = [f"{joint}.pos" for joint in SO101_MOTOR_NAMES]
    joints = {"dtype": "float32", "shape": (6,), "names": names}
    env_names = ["initial_rgb_x_m", "initial_rgb_y_m", "time_s"]
    first = next(verified_rows(manifest), None)
    if first is None:
        raise ValueError("No verified demonstrations")
    with np.load(data / first["file"]) as sample:
        has_side = observation_side(sample) is not None
        has_pose = "pose_id" in sample
    if has_side:
        env_names.append("neighbor_side")
    if has_pose:
        env_names.extend(["initial_neighbor_x_m", "initial_neighbor_y_m"])
    features = {
        OBS_STATE: joints,
        ACTION: dict(joints),
        OBS_ENV_STATE: {
            "dtype": "float32",
            "shape": (len(env_names),),
            "names": env_names,
        },
    }
    if has_pose:
        # A supervised label, never part of the observation at inference.
        features["expert_pose_id"] = {
            "dtype": "int64",
            "shape": (1,),
            "names": ["pose_id"],
        }
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".export-") as temp:
        root = Path(temp) / "dataset"
        ds = LeRobotDataset.create(
            repo_id="local/so101_grasp",
            root=root,
            robot_type="so101_follower",
            features=features,
            fps=manifest["fps"],
            use_videos=False,
        )
        try:
            for row in verified_rows(manifest):
                n = row["steps"]
                index = np.arange(n)
                times = (index / manifest["fps"]).astype(np.float32)
                with np.load(data / row["file"]) as demo:
                    target = np.column_stack(
                        (np.broadcast_to(demo["xy"], (n, 2)), times)
                    )
                    side = observation_side(demo)
                    if has_side != (side is not None):
                        raise ValueError("Mixed observation formats")
                    if has_side:
                        target = np.column_stack(
                            (target, np.full(n, side, dtype=np.float32))
                        )
                    if has_pose != ("pose_id" in demo):
                        raise ValueError("Mixed pose formats")
                    label = {}
                    if has_pose:
                        other = demo["neighbor_xy"]
                        if not has_side or other.shape != ((2,) if side else (0,)):
                            raise ValueError("Invalid neighbor observation")
                        if int(demo["pose_id"]) != row["pose_id"]:
                            raise ValueError("Invalid pose supervision")
                        target = np.column_stack(
                            (
                                target,
                                np.broadcast_to(
                                    other if side else np.zeros(2, dtype=np.float32),
                                    (n, 2),
                                ),
                            )
                        )
                        label["expert_pose_id"] = np.full(
                            (n, 1), row["pose_id"], dtype=np.int64
                        )
                    ds.save_episode(
                        episode_data={
                            "size": n,
                            "task": [row["task"]] * n,
                            "episode_index": ds.meta.total_episodes,
                            "index": [],
                            "task_index": [],
                            "frame_index": index,
                            "timestamp": times,
                            OBS_STATE: demo["state"],
                            ACTION: demo["action"],
                            OBS_ENV_STATE: target,
                            **label,
                        }
                    )
        finally:
            ds.finalize()
        if (ds.meta.total_episodes, ds.meta.total_frames) != (
            manifest["accepted"],
            manifest["frames"],
        ):
            raise RuntimeError("Export length mismatch")
        root.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    export(args.data, args.out)
