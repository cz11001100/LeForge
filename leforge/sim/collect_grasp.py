"""Collect paired top-camera demonstrations for ACT. No simulator poses in the samples."""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from check_grasp import SCENE, episode
from check_scene import load_scene, scene_variants
from grasp_cases import groups
from leforge.sim_ball_grasp import (
    FAR_POSES,
    FORWARD_POSES,
    REACH_POSES,
    extended_reach,
    locate_ball,
    open_reach,
    relative_neighbor,
    visual_side,
)

COLORS = ("red", "blue")


def clean_hold(row):
    return (
        row["outcome"] == "held"
        and not row["metrics"]["collisions"]
        and row["hold_drift_m"] <= 0.005
        and row["max_other_ball_xy_shift_m"] <= 0.005
    )


def verified_rows(manifest):
    """Only pass unassisted demonstrations that satisfy the full hold requirement."""
    if (
        manifest["split"] != "train"
        or manifest["fps"] != 30
        or not np.isfinite(manifest["hold_seconds"])
        or manifest["hold_seconds"] < 4
        or any(v["split"] != "train" for v in manifest["variants"])
    ):
        raise ValueError(
            "Expected 30 Hz training demonstrations with four-second holds"
        )
    required = int(np.ceil(manifest["fps"] * manifest["hold_seconds"]))
    variants = {v["name"] for v in manifest["variants"]}
    for row in manifest["rows"]:
        if "file" not in row:
            continue
        metrics = row["metrics"]
        if (
            row["variant"] not in variants
            or row["outcome"] != "held"
            or (manifest.get("clean_only") and not clean_hold(row))
            or (
                manifest.get("extended")
                and metrics.get("other_ball_contact_steps") != 0
            )
            or row["assisted"]
            or row["warnings"]
            or metrics["ball_state_corrections"]
            or metrics["grasp_assist_used"]
            or not metrics["stable_grasp"]
            or not metrics.get("bilateral_grip")
            or not metrics.get("max_lift_m", 0) >= 0.05
            or row["required_steps"] != required
            or not required <= metrics["grasp_stable_steps"] <= row["steps"]
            or Path(row["file"]).name != row["file"]
        ):
            raise ValueError(f"Unverified demonstration: {row['file']}")
        yield row


def observation_side(demo):
    """Keep legacy XY-only trajectories distinct from explicit camera misses."""
    if "neighbor_side" not in demo:
        return None
    value = demo["neighbor_side"]
    if value.shape != () or value.item() not in (-1, 0, 1):
        raise ValueError("Invalid neighbor_side in demonstration")
    return int(value.item())


class Demonstrator:
    """Capture exactly the RGB input seen by the expert and pre-action joint readings."""

    def __init__(
        self,
        env,
        poses=FAR_POSES,
        *,
        open_space=False,
        forward_grasps=False,
        extended=False,
    ):
        from leforge.sim_expert_teleop import SimGraspExpert

        self.env = env
        self.expert = SimGraspExpert(
            env,
            far_poses=poses,
            open_space=open_space,
            forward_grasps=forward_grasps,
            extended=extended,
        )
        if not self.expert.use_top_rgb or env.grasp_assist:
            raise ValueError("Demonstrations require the unassisted top RGB expert")

    @property
    def phase(self):
        return self.expert.phase

    def reset(self):
        self.expert.reset()
        self.states, self.actions = [], []
        self.image = self.env.render("top")
        self.target = locate_ball(
            self.image,
            self.env._target_ball,
            self.env.layout["cameras"]["top"],
            self.env._world.ball_radius,
        )

    def act(self):
        self.states.append(self.env._world.joint_state())
        action = self.expert.act(top_rgb=self.image)
        self.actions.append(action)
        return action

    def save(self, path):
        if self.target is None:
            raise RuntimeError("No visual target for a successful episode")
        np.savez_compressed(
            path,
            top_rgb=self.image,
            pose_id=self.expert.pose_id,
            neighbor_xy=(
                np.empty(0, dtype=np.float32)
                if self.expert.neighbor is None
                else self.expert.neighbor[:2].astype(np.float32)
            ),
            neighbor_side=visual_side(
                self.target, self.expert.neighbor, self.env._world.ball_radius
            ),
            xy=self.target[:2].astype(np.float32),
            state=np.asarray(self.states, dtype=np.float32),
            action=np.asarray(self.actions, dtype=np.float32),
        )


def collect_group(
    job, *, poses=FAR_POSES, open_space=False, forward_grasps=False, extended=False
):
    root, variant, color, seeds, seconds = job
    scene = load_scene(SCENE)
    env = scene.SO101Env(
        cameras={},
        randomize=variant.get("randomize", {}),
        instruction=f"grasp the {color} ball",
        grasp_assist=False,
        grasp_hold_seconds=seconds,
        episode_length=280 + int(np.ceil(30 * seconds)),
    )
    rows = []
    try:
        recorder = Demonstrator(
            env,
            poses,
            open_space=open_space,
            forward_grasps=forward_grasps,
            extended=extended,
        )
        for seed in seeds:
            result = episode(env, recorder, seed)
            row = {"variant": variant["name"], "task": env.instruction, **result}
            row["pose_id"] = recorder.expert.pose_id
            row["clearance_m"] = recorder.expert.clearance_m
            other = recorder.expert.neighbor
            eligible = clean_hold(row)
            if eligible and open_space:
                eligible = open_reach(recorder.target, other)
            if eligible and extended:
                eligible = (
                    other is not None
                    and extended_reach(
                        relative_neighbor(recorder.target, other),
                        env._world.ball_radius,
                    )
                    and not row["metrics"]["other_ball_contact_steps"]
                )
            if eligible:
                row["file"] = f"{variant['name']}-{color}-{seed}.npz"
                recorder.save(root / row["file"])
            rows.append(row)
    finally:
        env.close()
    return rows


def collect(
    out: Path,
    seed: int,
    count: int,
    workers: int,
    seconds: float = 4,
    extra_cases: Path | None = None,
    fallback_twist: float = FAR_POSES[-1].twist,
    straight_lift: bool = False,
    open_space: bool = False,
    forward_grasps: bool = False,
    extended: bool = False,
):
    import mujoco

    if out.exists():
        raise FileExistsError(out)
    if count < 0 or (count == 0 and not extra_cases) or workers <= 0 or seed < 0:
        raise ValueError("Invalid episode count, worker count or seed")
    if not np.isfinite(seconds) or seconds < 4:
        raise ValueError("Demonstrations must hold for at least four seconds")
    if not np.isfinite(fallback_twist):
        raise ValueError("Invalid wrist angle")
    poses = (*FAR_POSES[:-1], replace(FAR_POSES[-1], twist=fallback_twist))
    if open_space and straight_lift:
        raise ValueError("Open-space demonstrations require a wrist turn")
    if (forward_grasps or extended) and (
        straight_lift
        or open_space
        or fallback_twist != FAR_POSES[-1].twist
        or (forward_grasps and extended)
    ):
        raise ValueError("Choose a single set of turning poses")
    if straight_lift:
        poses = tuple(replace(p, lift_flex_deg=0.0) for p in poses)
    variants = scene_variants(SCENE, "train")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".collect-") as temp:
        root = Path(temp) / "demonstrations"
        root.mkdir()
        jobs = [
            (root, variant, color, range(i, min(i + 25, seed + count)), seconds)
            for i in range(seed, seed + count, 25)
            for variant in variants
            for color in COLORS
        ]
        if extra_cases:
            for variant, color, seeds in groups(extra_cases, variants):
                if any(seed <= i < seed + count for i in seeds):
                    raise ValueError("Extra cases overlap regular collection")
                jobs.append((root, variant, color, seeds, seconds))
        total = sum(len(job[3]) for job in jobs)
        rows = []
        with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
            for group in pool.map(
                partial(
                    collect_group,
                    poses=poses,
                    open_space=open_space,
                    forward_grasps=forward_grasps,
                    extended=extended,
                ),
                jobs,
            ):
                rows.extend(group)
                print(
                    f"attempted {len(rows)} / {total}",
                    flush=True,
                )
        accepted = [r for r in rows if "file" in r]
        recorded_poses = (
            REACH_POSES
            if extended
            else FORWARD_POSES
            if forward_grasps
            else dict(enumerate(poses, 1))
        )
        report = {
            "mujoco": mujoco.__version__,
            "fps": 30,
            "clean_only": True,
            "open_space": open_space,
            "forward_grasps": forward_grasps,
            "extended": extended,
            "far_poses": [dict(id=i, **asdict(p)) for i, p in recorded_poses.items()],
            "hold_seconds": seconds,
            "split": "train",
            "variants": variants,
            "layout": json.loads((SCENE / "layout.json").read_text(encoding="utf-8")),
            "attempts": len(rows),
            "accepted": len(accepted),
            "frames": sum(r["steps"] for r in accepted),
            "rows": rows,
        }
        (root / "manifest.json").write_text(
            json.dumps(report, ensure_ascii=False, allow_nan=False), encoding="utf-8"
        )
        root.rename(out)
    print(f"{len(accepted)}/{len(rows)} demonstrations saved in {out}")
    if not accepted:
        raise RuntimeError("No stable grasps")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--extra-cases", type=Path, help="Additional train triples from grasp_cases.py"
    )
    parser.add_argument(
        "--fallback-twist",
        type=float,
        default=FAR_POSES[-1].twist,
        help="Wrist twist in degrees for the last fallback pose",
    )
    parser.add_argument(
        "--straight-lift",
        action="store_true",
        help="Reproduce the original fixed-wrist lift for close pairs",
    )
    parser.add_argument(
        "--open-space",
        action="store_true",
        help="Collect only separated long reaches using a shallow pinch and wrist turn",
    )
    parser.add_argument("--seed", type=int, default=10000)
    parser.add_argument(
        "--extended", action="store_true", help="Collect only ordinary extended reaches"
    )
    parser.add_argument(
        "--forward-grasps",
        action="store_true",
        help="Use only camera-clear forward approaches for long, close pairs",
    )
    parser.add_argument(
        "--episodes", type=int, default=200, help="per training variant and colour"
    )
    parser.add_argument("--hold-seconds", type=float, default=4.0)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if sys.platform.startswith("linux"):
        os.environ.setdefault("MUJOCO_GL", "egl")
    collect(
        args.out.resolve(),
        args.seed,
        args.episodes,
        args.workers,
        args.hold_seconds,
        args.extra_cases,
        args.fallback_twist,
        args.straight_lift,
        args.open_space,
        args.forward_grasps,
        args.extended,
    )
