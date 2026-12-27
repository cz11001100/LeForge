"""Compare a LeRobot grasp export with its accepted NPZs, including every time step."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from collect_grasp import observation_side, verified_rows


def verify(data: Path, dataset: Path):
    manifest = json.loads((data / "manifest.json").read_text(encoding="utf-8"))
    rows = list(verified_rows(manifest))
    info = json.loads((dataset / "meta/info.json").read_text(encoding="utf-8"))
    tasks = {
        r["task"]: r["task_index"]
        for r in pq.read_table(dataset / "meta/tasks.parquet").to_pylist()
    }
    episodes = (
        pq.read_table(
            dataset / "meta/episodes",
            columns=[
                "episode_index",
                "length",
                "dataset_from_index",
                "dataset_to_index",
                "tasks",
            ],
        )
        .sort_by("episode_index")
        .to_pylist()
    )
    if (
        not rows
        or info["fps"] != manifest["fps"]
        or not len(rows)
        == len(episodes)
        == manifest["accepted"]
        == info["total_episodes"]
    ):
        raise ValueError("Inconsistent episode count or FPS")
    table = pq.read_table(sorted((dataset / "data").glob("*/*.parquet")))
    if not table.num_rows == info["total_frames"] == manifest["frames"]:
        raise ValueError("Inconsistent frame count")

    def values(name):
        col = table[name].combine_chunks()
        if hasattr(col, "values"):
            return col.values.to_numpy().reshape(len(col), -1)
        return col.to_numpy()

    columns = {k: values(k) for k in table.column_names}
    start = 0
    for i, (row, episode) in enumerate(zip(rows, episodes, strict=True)):
        n = row["steps"]
        if episode != {
            "episode_index": i,
            "length": n,
            "dataset_from_index": start,
            "dataset_to_index": start + n,
            "tasks": [row["task"]],
        }:
            raise ValueError(f"Episode metadata differs at {i}")
        span = slice(start, start + n)
        times = (np.arange(n) / manifest["fps"]).astype(np.float32)
        with np.load(data / row["file"]) as demo:
            target = [np.broadcast_to(demo["xy"], (n, 2)), times]
            side = observation_side(demo)
            if side is not None:
                target.append(np.full(n, side, dtype=np.float32))
            expected = {
                "action": demo["action"],
                "observation.state": demo["state"],
                "index": np.arange(start, start + n),
                "frame_index": np.arange(n),
                "episode_index": np.full(n, i),
                "task_index": np.full(n, tasks[row["task"]]),
                "timestamp": times,
            }
            if "pose_id" in demo:
                if demo["pose_id"].item() != row["pose_id"]:
                    raise ValueError(f"Incorrect pose at {i}")
                expected["expert_pose_id"] = np.full(n, row["pose_id"])
                target.append(
                    np.broadcast_to(demo["neighbor_xy"] if side else 0, (n, 2))
                )
            expected["observation.environment_state"] = np.column_stack(target)
            if expected.keys() != columns.keys():
                raise ValueError(f"Unexpected fields at episode {i}")
            for name, reference in expected.items():
                np.testing.assert_array_equal(
                    columns[name][span], reference, err_msg=f"episode {i}, field {name}"
                )
        start += n
    if start != len(table):
        raise ValueError("Unreferenced frame data")
    return {"episodes": len(rows), "frames": start}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.data, args.dataset)))
