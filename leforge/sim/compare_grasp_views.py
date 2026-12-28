"""Paired view audit on an existing pilot. One CPU core, no recapture or policy."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from check_grasp import SCENE
from check_scene import load_scene
from pilot_three_camera import dump, require
from verify_three_camera import visibility


def compare(pairs: Path, out: Path):
    seeds = json.loads((pairs / "plan.json").read_text())["seeds"]
    require(0 < len(seeds) <= 10, "Use only a small calibration pilot")
    scene = load_scene(SCENE)
    envs = {}
    results = []
    try:
        for seed in seeds:
            src = pairs / str(seed)
            records = json.loads((src / "verification.json").read_text())["episodes"]
            data = pq.read_table(
                src / "dataset/data",
                columns=["episode_index", "frame_index", "action", "observation.state"],
            )
            for idx, row in enumerate(records):
                task = row["task"]
                if task not in envs:
                    envs[task] = scene.SO101Env(
                        instruction=task,
                        cameras={},
                        grasp_hold_seconds=20,
                        grasp_assist=False,
                    )
                env = envs[task]
                _, initial = env.reset(seed=seed)
                require(
                    row["seed"] == seed
                    and initial["ball_positions_cm"] == row["replay"]["positions_cm"],
                    "Reset mismatch",
                )
                w = env._world
                snapshots = {
                    v["frame"]: k for k, v in row["replay"]["snapshots"].items()
                }
                views = {}
                episode = data.filter(data["episode_index"].to_numpy() == idx).sort_by(
                    "frame_index"
                )
                require(episode.num_rows == row["frames"], "Frame count mismatch")
                for step, rec in enumerate(episode.to_pylist()):
                    require(step == rec["frame_index"], "Missing frame")
                    np.testing.assert_array_equal(
                        w.joint_state(), rec["observation.state"]
                    )
                    if step in snapshots:
                        if w.renderer is None:
                            w.render("front")
                        views[snapshots[step]] = {
                            name: visibility(w, name, env._target_ball)
                            for name in ("front", "front_lift")
                        }
                    _, _, _, _, info = env.step(
                        np.array(rec["action"], dtype=np.float32)
                    )
                require(
                    not info["metrics"]["ball_state_corrections"]
                    and not info["metrics"]["grasp_assist_used"],
                    "Invalid replay",
                )
                results.append({"seed": seed, "task": task, "views": views})
                print(
                    seed,
                    task,
                    [v["pixels"] for v in views["hold"].values()],
                    flush=True,
                )
    finally:
        for env in envs.values():
            env.close()
    totals = {}
    for name in ("front", "front_lift"):
        totals[name] = {}
        for phase in results[0]["views"]:
            samples = [r["views"][phase][name] for r in results]
            pixels = [s["pixels"] for s in samples]
            totals[name][phase] = {
                "visible": sum(x > 0 for x in pixels),
                "outside": sum(s["outside_fov"] for s in samples),
                "border": sum(s["border"] for s in samples),
                "min_pixels": min(pixels),
                "median_pixels": float(np.median(pixels)),
            }
    dump(out, {"summary": totals, "episodes": results})
    print(totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    compare(args.pairs, args.out)
