"""Select reproducible long reaches for collection or regression.

Scene reset metadata is used only to select the benchmark, never to drive the arm.
The saved list contains no actions, poses, planner decisions or predictions.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
from check_grasp import SCENE
from check_scene import load_scene, scene_variants
from leforge.sim_ball_grasp import (
    PAN_ORIGIN,
    extended_reach,
    open_reach,
    relative_neighbor,
)


def select_extended(seed, count):
    """Round-robin training variants. Keep both colours and only the reset keys."""
    scene = load_scene(SCENE)
    cases = []
    variants = scene_variants(SCENE, "train")
    environments = []
    try:
        for v in variants:
            environments.append(
                scene.SO101Env(cameras={}, randomize=v["randomize"], grasp_assist=False)
            )
        for i in range(seed, seed + 100 * count):
            for v, env in zip(variants, environments, strict=True):
                _, initial = env.reset(seed=i)
                xy = [
                    np.array(scene.user_cm_to_mj(*initial["ball_positions_cm"][k]))
                    for k in ("red_ball", "blue_ball")
                ]
                for j, color in enumerate(("red", "blue")):
                    if extended_reach(
                        relative_neighbor(xy[j], xy[1 - j]), env._world.ball_radius
                    ):
                        cases.append([v["name"], color, i])
                        if len(cases) == count:
                            return cases
    finally:
        for env in environments:
            env.close()
    raise RuntimeError("Not enough extended reaches")


def select(seed, count, open_space=False):
    scene = load_scene(SCENE)
    variant = next(v for v in scene_variants(SCENE, "train") if v["name"] == "center")
    env = scene.SO101Env(cameras={}, randomize=variant["randomize"], grasp_assist=False)
    cases = []
    try:
        for i in range(seed, seed + 500 * count):
            _, initial = env.reset(seed=i)
            xy = [
                np.array(scene.user_cm_to_mj(*initial["ball_positions_cm"][k]))
                for k in ("red_ball", "blue_ball")
            ]
            for j, color in enumerate(("red", "blue")):
                d = xy[j] - PAN_ORIGIN
                o = xy[1 - j] - xy[j]
                reach = np.linalg.norm(d)
                if open_space:
                    if open_reach(xy[j], xy[1 - j]):
                        cases.append(["center", color, i])
                        if len(cases) == count:
                            return cases
                    continue
                if not 0.372 < reach < 0.394 or np.linalg.norm(o) >= 0.084:
                    continue
                lateral = (d[0] * o[1] - d[1] * o[0]) / reach
                if 0.016 < lateral < 0.067 and np.dot(d, o) / reach < -0.019:
                    cases.append(["center", color, i])
                    if len(cases) == count:
                        return cases
    finally:
        env.close()
    raise RuntimeError("Not enough qualifying placements in the search range")


def groups(path, variants, batch=25):
    """Group explicit trials, rejecting duplicates and out-of-split variants."""
    entries = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("Expected a nonempty list of cases")
    names = {v["name"]: v for v in variants}
    grouped = {}
    for name, color, seed in entries:
        if (
            name not in names
            or color not in ("red", "blue")
            or type(seed) is not int
            or seed < 0
        ):
            raise ValueError(f"Invalid case: {name}/{color}/{seed}")
        seeds = grouped.setdefault((name, color), [])
        if seed in seeds:
            raise ValueError("Duplicate case")
        seeds.append(seed)
    return [
        (names[name], color, seeds[start : start + batch])
        for (name, color), seeds in grouped.items()
        for start in range(0, len(seeds), batch)
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--extended",
        action="store_true",
        help="Select ordinary long reaches across training variants",
    )
    mode.add_argument(
        "--open-space",
        action="store_true",
        help="Select long reaches with a separated neighbour",
    )
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.seed < 0 or args.count < 1 or args.out.exists():
        parser.error("Expected a nonnegative seed, positive count and new path")
    if sys.platform.startswith("linux"):
        os.environ.setdefault("MUJOCO_GL", "egl")
    cases = (
        select_extended(args.seed, args.count)
        if args.extended
        else select(args.seed, args.count, args.open_space)
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(cases, f, indent=2)
    print(len(cases), cases[0], cases[-1])
