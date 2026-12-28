"""Perturb the first target estimate on every prior pose-4/5 trial, independent of success.

With no model, compare the two expert lifts. With --model, run the same offsets
through ACT. Perception errors never change the MuJoCo state or the scoring.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np
from check_grasp import SCENE, episode
from check_scene import load_scene
from compare_grasp_act import GraspACT, Trial, summarize
from leforge.sim_ball_grasp import FAR_POSES, PAN_ORIGIN, locate_ball

DIRECTIONS = {
    "nominal": (0, 0),
    "out": (1, 0),
    "in": (-1, 0),
    "left": (0, 1),
    "right": (0, -1),
}


def shifted_center(xyz, direction, error_mm):
    if xyz is None:
        return None
    result = xyz.copy()
    axis = xyz[:2] - PAN_ORIGIN
    axis /= np.linalg.norm(axis)
    radial, lateral = DIRECTIONS[direction]
    result[:2] += (
        error_mm * 0.001 * (radial * axis + lateral * np.array([-axis[1], axis[0]]))
    )
    return result


def run_batch(job):
    import torch

    from leforge import grasp_act, sim_expert_teleop

    torch.set_num_threads(1)
    cases, seconds, error_mm, model = job
    scene = load_scene(SCENE)
    env = scene.SO101Env(
        cameras={},
        grasp_assist=False,
        grasp_hold_seconds=seconds,
        episode_length=280 + int(np.ceil(seconds * 30)),
    )
    results = []
    try:
        if model:
            actors = {"act": Trial(env, GraspACT(model), learned=True)}
            module = grasp_act
        else:
            module = sim_expert_teleop
            fixed = tuple(replace(p, lift_flex_deg=0) for p in FAR_POSES)
            actors = {
                key: Trial(
                    env, module.SimGraspExpert(env, far_poses=poses), learned=False
                )
                for key, poses in (("straight", fixed), ("turn", FAR_POSES))
            }
        for case in cases:
            env.instruction = (
                "grasp the " + case["target"].removesuffix("_ball") + " ball"
            )
            initial = None
            for direction in DIRECTIONS:

                def noisy_target(*args, offset=direction):
                    return shifted_center(locate_ball(*args), offset, error_mm)

                row = {
                    "seed": case["seed"],
                    "target": case["target"],
                    "reference_pose": case["act"]["pose_id"],
                    "direction": direction,
                    "rgb_sha256": case["rgb_sha256"],
                }
                # Only the target detector bound in the controller is changed.
                # The separate neighbour detector and the physical scene stay intact.
                with patch.object(module, "locate_ball", noisy_target):
                    for name, actor in actors.items():
                        result = episode(env, actor, case["seed"])
                        if initial is None:
                            initial = actor.joints
                        if (
                            result["positions_cm"] != case["act"]["positions_cm"]
                            or hashlib.sha256(actor.image.tobytes()).hexdigest()
                            != case["rgb_sha256"]
                            or not np.array_equal(initial, actor.joints)
                        ):
                            raise RuntimeError(
                                f"Unmatched reset for seed {case['seed']}"
                            )
                        result["pose_id"] = actor.actor.pose_id
                        row[name] = result
                results.append(row)
    finally:
        env.close()
    return results


def evaluate(reference, out, model=None, seconds=20, error_mm=0.5, workers=6):
    if out.exists():
        raise FileExistsError(out)
    if (
        workers < 1
        or not np.isfinite([seconds, error_mm]).all()
        or seconds < 4
        or error_mm <= 0
    ):
        raise ValueError("Invalid worker count, hold time or offset")
    source = json.loads(reference.read_text(encoding="utf-8"))
    cases = [r for r in source["rows"] if r["act"].get("pose_id") in (4, 5)]
    if (
        not cases
        or any(r["variant"] != "center" for r in cases)
        or source["grasp_assist"]
    ):
        raise ValueError("Expected unassisted center cases with fallback grasps")
    if len({(r["seed"], r["target"]) for r in cases}) != len(cases):
        raise ValueError("Duplicate reference cases")
    if model:
        meta = json.loads((model / "grasp_act.json").read_text(encoding="utf-8"))
        if set(meta["training_seeds"]).intersection(r["seed"] for r in cases):
            raise ValueError("Evaluation seeds overlap training")
    jobs = [
        (cases[i::workers], seconds, error_mm, model)
        for i in range(min(workers, len(cases)))
    ]
    with ProcessPoolExecutor(max_workers=len(jobs)) as pool:
        rows = [row for batch in pool.map(run_batch, jobs) for row in batch]
    summary = {
        name: {
            d: summarize([r for r in rows if d == r["direction"] or d == "all"], name)
            for d in ["all", *DIRECTIONS]
        }
        for name in (["act"] if model else ["straight", "turn"])
    }
    report = {
        "hold_seconds": seconds,
        "offset_mm": error_mm,
        "reference_sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
        "model": str(model) if model else None,
        "summary": summary,
        "rows": rows,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as f:
        json.dump(report, f, allow_nan=False, indent=2)
    for key, metrics in summary.items():
        print(key, {d: m["held_clean"] for d, m in metrics.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--hold-seconds", type=float, default=20)
    parser.add_argument("--error-mm", type=float, default=0.5)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if os.name == "posix":
        os.environ.setdefault("MUJOCO_GL", "egl")
    evaluate(
        args.reference,
        args.out,
        args.model,
        args.hold_seconds,
        args.error_mm,
        args.workers,
    )
