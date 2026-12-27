"""Audit local 30 Hz three-camera LeRobot v3 red-ball demonstrations.

The legacy recordings lack reset seeds. Estimate the two initial ball centres
from the first top frame, then compare recorded commands and the RGB expert
under identical physics. Only set poses at reset, never during a trajectory.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import pyarrow.parquet as pq
from check_grasp import SCENE, episode
from check_scene import load_scene
from diagnose_grasp_act import CAMERAS, ImageACT
from leforge.keyboard_ee import SO101_MOTOR_NAMES
from leforge.sim_ball_grasp import locate_ball
from leforge.sim_expert_teleop import SimGraspExpert

if sys.platform.startswith("linux"):
    os.environ.setdefault("MUJOCO_GL", "egl")

import mujoco


class Dataset:
    """Read a contiguous v3 recording with one video file per camera."""

    def __init__(self, root):
        self.root = root
        info = json.loads((root / "meta/info.json").read_text())
        names = [f"{joint}.pos" for joint in SO101_MOTOR_NAMES]
        if info["fps"] != 30 or any(
            info["features"][k]["names"] != names
            for k in ("action", "observation.state")
        ):
            raise ValueError("Expected 30 Hz with aligned motor names")
        self.episodes = (
            pq.read_table(root / "meta/episodes").sort_by("episode_index").to_pylist()
        )
        data = pq.read_table(root / "data").sort_by("index")
        self.state = np.asarray(data["observation.state"].to_pylist(), dtype=np.float32)
        self.action = np.asarray(data["action"].to_pylist(), dtype=np.float32)
        if (
            not self.episodes
            or self.state.shape != (len(data), 6)
            or self.state.shape != self.action.shape
            or not np.isfinite([self.state, self.action]).all()
        ):
            raise ValueError("Invalid state or action arrays")
        cursor = 0
        np.testing.assert_array_equal(
            data["index"].to_numpy(), np.arange(len(self.action))
        )
        for i, row in enumerate(self.episodes):
            lo, hi = row["dataset_from_index"], row["dataset_to_index"]
            if (
                lo != cursor
                or row["episode_index"] != i
                or hi - lo < 3
                or hi - lo != row["length"]
                or row["tasks"] != ["grasp the red ball"]
            ):
                raise ValueError(f"Invalid episode {i}")
            cursor = hi
            block = data.slice(lo, hi - lo)
            np.testing.assert_array_equal(
                block["episode_index"].to_numpy(), np.full(hi - lo, i)
            )
            np.testing.assert_array_equal(
                block["frame_index"].to_numpy(), np.arange(hi - lo)
            )
            np.testing.assert_allclose(
                block["timestamp"].to_numpy(), np.arange(hi - lo) / 30, atol=1e-5
            )
            for name in CAMERAS:
                prefix = f"videos/observation.images.{name}/"
                if row[prefix + "file_index"] or row[prefix + "chunk_index"]:
                    raise ValueError("Expected one video per camera")
                np.testing.assert_allclose(
                    [
                        row[prefix + "from_timestamp"] * 30,
                        row[prefix + "to_timestamp"] * 30,
                    ],
                    [lo, hi],
                    atol=1e-3,
                )
        if cursor != len(self.action):
            raise ValueError("Unassigned frames")

    def frames(self, cameras, indices):
        selected = set(indices)
        videos = {}
        try:
            for k in cameras:
                cap = cv2.VideoCapture(
                    str(
                        self.root
                        / f"videos/observation.images.{k}/chunk-000/file-000.mp4"
                    )
                )
                videos[k] = cap
                if (
                    cap.get(cv2.CAP_PROP_FRAME_COUNT) != len(self.action)
                    or cap.get(cv2.CAP_PROP_FPS) != 30
                ):
                    raise ValueError(f"Wrong length or fps for {k}")
            for t in range(len(self.action)):
                if not all(v.grab() for v in videos.values()):
                    raise ValueError(f"Decode failure at frame {t}")
                if t in selected:
                    yield (
                        t,
                        {
                            k: cv2.cvtColor(v.retrieve()[1], cv2.COLOR_BGR2RGB)
                            for k, v in videos.items()
                        },
                    )
        finally:
            for v in videos.values():
                v.release()


class Playback:
    phase = "running"

    def __init__(self, env, actions):
        self.env, self.actions = env, actions

    def reset(self):
        self.states = []

    def act(self):
        t = self.env._steps
        self.states.append(self.env._world.joint_state())
        return self.actions[min(t, len(self.actions) - 1)].copy()


def paired_env(scene):
    class InitialFrameEnv(scene.SO101Env):
        def reset(self, seed=None, **kwargs):
            obs, info = super().reset(seed=seed, **kwargs)
            w = self._world
            for name, point in self.centres.items():
                adr = w._free_qadr(w.ball_bodies[name])
                w.data.qpos[adr : adr + 2] = point[:2]
                w.ball_respawn_qpos[name][:2] = point[:2]
                info["ball_positions_cm"][name] = scene.mj_to_user_cm(*point[:2])
            mujoco.mj_forward(w.model, w.data)
            self._ball_z0 = w.ball_height(self._target_ball)
            return obs, info

    return InitialFrameEnv(
        cameras={},
        randomize={"joints": 0},
        grasp_assist=False,
        grasp_hold_seconds=10,
        episode_length=580,
    )


def first_frame_centres(env, rgb):
    camera = env.layout["cameras"]["top"]
    radius = env.layout["balls"]["radius_cm"] / 100
    return {
        name: locate_ball(rgb, name, camera, radius)
        for name in ("red_ball", "blue_ball")
    }


def replay(ds):
    env = paired_env(load_scene(SCENE))
    rows = []
    try:
        starts = [ep["dataset_from_index"] for ep in ds.episodes]
        for i, (lo, images) in enumerate(ds.frames(["up"], starts)):
            hi = ds.episodes[i]["dataset_to_index"]
            centres = first_frame_centres(env, images["up"])
            if any(x is None for x in centres.values()):
                rows.append({"index": i, "outcome": "missing_pose"})
                continue
            env.centres = centres
            env.initial_joints = ds.state[lo].copy()
            actor = Playback(env, ds.action[lo:hi])
            result = episode(env, actor, i)
            reference = episode(env, SimGraspExpert(env), i)
            # Early free-space motion isolates timing from contact differences.
            n = min(30, hi - lo - 2)
            actual = np.array(actor.states)[1 : n + 1, :5]
            errors = [
                float(np.abs(actual - ds.state[lo + j : lo + j + n, :5]).mean())
                for j in (0, 1, 2)
            ]
            rows.append(
                {
                    "index": i,
                    "length": hi - lo,
                    "final_gripper": float(ds.action[hi - 1, 5]),
                    "state_mae_deg_lags_minus1_0_plus1": errors,
                    "outcome": result["outcome"],
                    "playback": result,
                    "expert": reference,
                }
            )
    finally:
        env.close()
    paired = [row for row in rows if "playback" in row]
    summary = {
        "recordings": len(rows),
        "frames": len(ds.state),
        "paired": len(paired),
        "expert": dict(Counter(r["expert"]["outcome"] for r in paired)),
        "playback": dict(Counter(r["outcome"] for r in rows)),
        "state_mae_deg_lags_minus1_0_plus1": np.mean(
            [r["state_mae_deg_lags_minus1_0_plus1"] for r in paired], axis=0
        ).tolist()
        if paired
        else None,
        "final_gripper": dict(
            Counter(float(ds.action[e["dataset_to_index"] - 1, 5]) for e in ds.episodes)
        ),
    }
    return {"summary": summary, "rows": rows}


def check_stats(ds, path):
    from safetensors.numpy import load_file

    pre = load_file(next(path.glob("policy_preprocessor*normalizer*.safetensors")))
    post = load_file(next(path.glob("policy_postprocessor*normalizer*.safetensors")))
    errors = {}
    for name, a in (("action", ds.action), ("observation.state", ds.state)):
        for agg in ("mean", "std"):
            key = f"{name}.{agg}"
            ref = getattr(np, agg)(a.astype(float), axis=0)
            errors[key] = float(np.max(np.abs(pre[key] - ref)))
            if name == "action":
                np.testing.assert_allclose(pre[key], post[key])
    for key in CAMERAS:
        for k, values in (
            ("mean", [0.485, 0.456, 0.406]),
            ("std", [0.229, 0.224, 0.225]),
        ):
            np.testing.assert_allclose(
                pre[f"observation.images.{key}.{k}"].ravel(), values
            )
    return errors


def open_loop(ds, args):
    # Feed recorded observations to each model. Never cross an episode
    # boundary, even where ACT would pad the training target to 100 steps.
    models = {f"{p.parent.name}/{p.name}": ImageACT(p, args.device) for p in args.model}
    if len(models) != len(args.model):
        raise ValueError("Duplicate checkpoint labels")
    checks = {f"{p.parent.name}/{p.name}": check_stats(ds, p) for p in args.model}
    frames = {}
    for e in ds.episodes:
        for t in range(e["dataset_from_index"], e["dataset_to_index"], 10):
            frames[t] = e
    rows = []
    for t, images in ds.frames(CAMERAS, frames):
        ep = frames[t]
        for name, policy in models.items():
            pred = policy.predict(ds.state[t], images)
            target = ds.action[t : min(t + len(pred), ep["dataset_to_index"])]
            delta = np.abs(pred[: len(target)] - target)
            row = {
                "controller": name,
                "index": ep["episode_index"],
                "frame": t - ep["dataset_from_index"],
            }
            for a, b in [(0, 1), (0, 10), (10, 30), (30, 100)]:
                if a < len(delta):
                    err = delta[a:b]
                    row[f"{a}:{b}"] = {"n": len(err), "mae": err.mean(axis=0).tolist()}
            rows.append(row)
    if not rows:
        raise ValueError("No paired frames to check")
    summary = {}
    for name in models:
        summary[name] = {}
        for k in ("0:1", "0:10", "10:30", "30:100"):
            items = [r[k] for r in rows if r["controller"] == name and k in r]
            if not items:
                continue
            mean = np.average(
                [x["mae"] for x in items], axis=0, weights=[x["n"] for x in items]
            )
            summary[name][k] = {
                "arm_mae_deg": float(mean[:5].mean()),
                "jaw_mae": float(mean[5]),
                "mae": mean.tolist(),
            }
    return {
        "summary": summary,
        "anchors": len(frames),
        "max_stat_errors": checks,
        "rows": rows,
    }


def visual_sync(ds, step):
    """Compare a replay render to the adjacent decoded frames on each stream."""
    env = paired_env(load_scene(SCENE))
    starts = [
        ep["dataset_from_index"] for ep in ds.episodes if ep["length"] >= step + 2
    ]
    indices = {lo + j: (lo, j) for lo in starts for j in (0, step - 1, step, step + 1)}
    rows = []
    try:
        for t, images in ds.frames(CAMERAS, indices):
            lo, j = indices[t]
            if j == 0:
                centres = first_frame_centres(env, images["up"])
                if any(x is None for x in centres.values()):
                    continue
                env.centres = centres
                env.initial_joints = ds.state[lo].copy()
                env.reset(seed=lo)
                for a in ds.action[lo : lo + step]:
                    env.step(a)
                actual = {k: env.render(c) for k, c in CAMERAS.items()}
                row = {k: [] for k in CAMERAS}
                rows.append(row)
            elif all(x is not None for x in centres.values()):
                for k, rgb in images.items():
                    row[k].append(float(cv2.absdiff(rgb, actual[k]).mean()))
    finally:
        env.close()
    if not rows:
        raise ValueError("No paired frames to check")
    summary = {}
    for k in CAMERAS:
        errors = np.array([r[k] for r in rows])
        summary[k] = {
            "mae_lags_minus1_0_plus1": errors.mean(axis=0).tolist(),
            "best_lag_counts": np.bincount(errors.argmin(axis=1), minlength=3).tolist(),
        }
    return {"summary": summary, "rows": rows}


def perturb(job):
    """Vary a single input to the replay. Original dataset files remain read-only."""
    root, rows, dx, dy, minimum = job
    ds = Dataset(root)
    scene = load_scene(SCENE)
    env = paired_env(scene)
    outputs = []
    try:
        for q in rows:
            if "playback" not in q:
                continue
            i = q["index"]
            ep = ds.episodes[i]
            lo, hi = ep["dataset_from_index"], ep["dataset_to_index"]
            env.initial_joints = ds.state[lo].copy()
            centres = {
                name: np.array(scene.user_cm_to_mj(*p))
                for name, p in q["playback"]["positions_cm"].items()
            }
            centres["red_ball"] += np.array([dx, dy]) * 0.001
            env.centres = centres
            commands = ds.action[lo:hi].copy()
            if minimum:
                commands[:, 5] = np.maximum(commands[:, 5], minimum)
            outputs.append(episode(env, Playback(env, commands), i))
    finally:
        env.close()
    return {
        "x_mm": dx,
        "y_mm": dy,
        "min_jaw": minimum,
        "stable": {
            k: sum(q["metrics"]["grasp_max_stable_steps"] >= k for q in outputs)
            for k in [5, 45, 120, 300]
        },
        "outcomes": dict(Counter(q["outcome"] for q in outputs)),
        "rows": outputs,
    }


def sensitivity(ds, path, workers):
    from concurrent.futures import ProcessPoolExecutor

    report = json.loads(path.read_text())
    rows = report["rows"]
    if (
        report["dataset"] != ds.root.name
        or len(rows) != len(ds.episodes)
        or not any("playback" in r for r in rows)
    ):
        raise ValueError("Expected a replay report for this dataset")
    cases = [(0, 0, g) for g in (0, 28, 32, 34)] + [
        (2, 0, 0),
        (-2, 0, 0),
        (0, 2, 0),
        (0, -2, 0),
    ]
    with ProcessPoolExecutor(max_workers=min(len(cases), workers)) as pool:
        results = list(pool.map(perturb, [(ds.root, rows, *case) for case in cases]))
    if [q["outcome"] for q in results[0]["rows"]] != [
        r["outcome"] for r in rows if "playback" in r
    ]:
        raise RuntimeError("Unmodified replay differs from reference")
    return {
        "summary": [{k: v for k, v in row.items() if k != "rows"} for row in results],
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--model", type=Path, nargs="+")
    modes.add_argument("--visual-sync", action="store_true")
    modes.add_argument(
        "--sensitivity", type=Path, help="Replay report with initial positions"
    )
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--sync-step", type=int, default=40)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Use a new output path")
    if args.workers < 1:
        parser.error("Worker count must be positive")
    ds = Dataset(args.dataset)
    if args.visual_sync:
        if args.sync_step < 2 or args.sync_step + 2 > min(
            ep["length"] for ep in ds.episodes
        ):
            parser.error("Select a step with both neighbours in every episode")
        report = visual_sync(ds, args.sync_step)
        report["step"] = args.sync_step
    elif args.sensitivity:
        report = sensitivity(ds, args.sensitivity, args.workers)
    elif args.model:
        report = open_loop(ds, args)
    else:
        report = replay(ds)
    report.update(mujoco=mujoco.__version__, dataset=args.dataset.name)
    print(report["summary"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
