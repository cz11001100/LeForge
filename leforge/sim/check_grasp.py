"""Run the tabletop RGB expert on every requested placement, with no grasp aid."""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from check_scene import HERE, load_scene, scene_variants

SCENE = HERE / "so101-tabletop-mujoco"


def episode(env, expert, seed: int) -> dict:
    _, initial = env.reset(seed=seed)
    expert.reset()
    world = env._world
    body = world.ball_bodies[initial["target_ball"]]
    other = next(b for b in world.ball_bodies.values() if b != body)
    other_xy = world.data.xpos[other, :2].copy()
    max_other_shift = 0.0
    previous = world.joint_state()
    first_jump = None
    max_jump = 0.0
    hold_start = None
    drift = 0.0
    min_lift = None
    assisted = False
    ten_second = None
    ten_ticks = int(np.ceil(10 * env.fps))
    while True:
        action = np.asarray(expert.act(), dtype=np.float32)
        jump = float(np.max(np.abs(action[:5] - previous[:5])))
        if first_jump is None:
            first_jump = jump
        max_jump = max(max_jump, jump)
        previous = action.copy()
        _, _, done, timeout, info = env.step(action)
        max_other_shift = max(
            max_other_shift,
            float(np.linalg.norm(world.data.xpos[other, :2] - other_xy)),
        )
        metrics = info["metrics"]
        assisted |= bool(
            info["grasp_assist"]
            or metrics["grasp_assist_used"]
            or info["grasp_assist_attached"]
        )
        if metrics["grasp_stable_steps"]:
            position = world.data.xpos[body]
            if hold_start is None:
                hold_start = position.copy()
                min_lift = info["lift"]
                drift = 0.0
            drift = max(drift, float(np.linalg.norm(position - hold_start)))
            min_lift = min(min_lift, info["lift"])
            # Record the first 10 s verdict before a longer hold can change it.
            # Use the same approach allowance as a standalone 10 s run.
            if (
                ten_second is None
                and metrics["grasp_stable_steps"] == ten_ticks
                and env._steps <= 280 + ten_ticks
                and not (
                    assisted
                    or metrics["ball_state_corrections"]
                    or world.data.warning.number.any()
                )
            ):
                ten_second = {
                    "step": env._steps,
                    "clean": bool(
                        not metrics["collisions"]
                        and drift <= 0.005
                        and max_other_shift <= 0.005
                    ),
                }
        else:
            hold_start = min_lift = None
            drift = 0.0
        if done or timeout or expert.phase == "miss":
            break
    warnings = int(np.sum(world.data.warning.number))
    if assisted or metrics["ball_state_corrections"] or warnings:
        outcome = "invalid_physics"
    elif (
        done
        and metrics["stable_grasp"]
        and metrics["grasp_stable_steps"] >= env.grasp_hold_steps
    ):
        outcome = "held"
    elif expert.phase == "miss":
        outcome = "no_plan"
    elif not metrics["gripper_ball_contact_steps"]:
        outcome = "no_contact"
    elif metrics["max_lift_m"] < 0.05:
        outcome = "below_height"
    else:
        outcome = "lost_hold"
    return {
        "seed": seed,
        "target": initial["target_ball"],
        "positions_cm": initial["ball_positions_cm"],
        "outcome": outcome,
        "steps": env._steps,
        "assisted": assisted,
        "warnings": warnings,
        "required_steps": env.grasp_hold_steps,
        "ten_second": ten_second,
        "initial_command_delta_deg": first_jump,
        "max_command_delta_deg": max_jump,
        "max_other_ball_xy_shift_m": max_other_shift,
        "min_held_lift_m": min_lift,
        "hold_drift_m": drift if hold_start is not None else None,
        "metrics": metrics,
    }


def run_group(job):
    from leforge.sim_expert_teleop import SimGraspExpert

    variant, color, seeds, seconds = job
    scene = load_scene(SCENE)
    # Render the top camera once for planning. The environment can skip
    # generating three unused images on every subsequent control step.
    env = scene.SO101Env(
        instruction=f"grasp the {color} ball",
        randomize=variant["randomize"],
        grasp_assist=False,
        grasp_hold_seconds=seconds,
        episode_length=280 + int(np.ceil(seconds * 30)),
        cameras={},
    )
    try:
        expert = SimGraspExpert(env)
        if not expert.use_top_rgb or env.grasp_assist:
            raise RuntimeError("需要启用顶视相机规划并关闭抓取辅助")
        return [
            {
                "split": variant["split"],
                "variant": variant["name"],
                **episode(env, expert, seed),
            }
            for seed in seeds
        ]
    finally:
        env.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("train", "holdout", "all"), default="all")
    parser.add_argument("--seed", type=int, default=3000, help="每组的起始种子")
    parser.add_argument(
        "--episodes", type=int, default=10, help="每种球色、每个场景变体的回合数"
    )
    parser.add_argument("--hold-seconds", type=float, default=4.0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--out", type=Path, default=HERE / "out" / "grasp-check.json")
    args = parser.parse_args()
    if args.episodes < 1 or args.workers < 1 or args.seed < 0:
        parser.error("回合数、并发数须大于零，种子须非负")
    if sys.platform.startswith("linux"):
        os.environ.setdefault("MUJOCO_GL", "egl")
    import mujoco

    scene = load_scene(SCENE)
    if (
        not np.isfinite(args.hold_seconds)
        or args.hold_seconds < scene.GRASP_HOLD_SECONDS
    ):
        parser.error("保持时长必须为有限值并满足场景下限")
    seeds = range(args.seed, args.seed + args.episodes)
    jobs = [
        (variant, color, seeds, args.hold_seconds)
        for variant in scene_variants(SCENE, args.split)
        for color in ("red", "blue")
    ]
    if args.workers > 1:
        with ProcessPoolExecutor(max_workers=min(args.workers, len(jobs))) as pool:
            groups = list(pool.map(run_group, jobs))
    else:
        groups = list(map(run_group, jobs))
    rows = [row for group in groups for row in group]
    held = [r for r in rows if r["outcome"] == "held"]
    summary = {
        "episodes": len(rows),
        "held": len(held),
        "assisted": sum(r["assisted"] for r in rows),
        "corrections": sum(r["metrics"]["ball_state_corrections"] for r in rows),
        "warnings": sum(r["warnings"] for r in rows),
        "min_held_lift_m": min((r["min_held_lift_m"] for r in held), default=None),
        "max_hold_drift_m": max((r["hold_drift_m"] for r in held), default=None),
    }
    report = {
        "mujoco": mujoco.__version__,
        "planner": "top_rgb",
        "grasp_assist": False,
        "hold_seconds": args.hold_seconds,
        "lift_m": scene.LIFT_SUCCESS,
        "max_speed_m_s": scene.GRASP_MAX_SPEED,
        "summary": summary,
        "rows": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    for group in groups:
        count = sum(row["outcome"] == "held" for row in group)
        print(
            group[0]["split"],
            group[0]["variant"],
            group[0]["target"],
            f"{count}/{len(group)}",
        )
    print(f"{len(held)}/{len(rows)} 回合通过，报告已写入 {args.out}")
    return 0 if len(held) == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
