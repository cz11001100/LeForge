"""Stage 4 only: paired SO-101 lift demonstrations. Default is a read-only plan."""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from uuid import uuid4


def plan():
    # Reserve separate seed ranges for pilots and future independent evaluations.
    return [
        {"seed": seed, "split": "validation" if seed % 10 == 9 else "train"}
        for seed in range(1500000, 1500100)
    ]


def write_json(path, payload):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, allow_nan=False, indent=2) + "\n")
    os.replace(temporary, path)


def file_hashes(folder):
    hashes = {}
    for f in sorted(folder.rglob("*")):
        if f.is_file() and f.relative_to(folder).parts[0] not in (
            "checksums.json",
            "verification.json",
            "recorded-sources",
            "views.html",
        ):
            with f.open("rb") as handle:
                hashes[f.relative_to(folder).as_posix()] = hashlib.file_digest(
                    handle, "sha256"
                ).hexdigest()
    return hashes


def inspect_pair(folder, entry, sources):
    import numpy as np
    import pyarrow.parquet as pq
    from leforge.grasp_task import LIFT_CAMERAS, LIFT_SCHEMA, TASKS, task_values
    from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_STATE
    from pilot_three_camera import FPS, require

    manifest = json.loads((folder / "manifest.json").read_text())
    require(
        manifest["sha256"] == sources and manifest["split"] == entry["split"],
        "Source or split mismatch",
    )
    require(
        manifest["camera_map"] == LIFT_CAMERAS and not manifest["grasp_assist"],
        "Unexpected scene",
    )
    require(
        json.loads((folder / "grasp_task.json").read_text()) == LIFT_SCHEMA,
        "Wrong instructions",
    )
    data = folder / "dataset"
    meta = json.loads((data / "meta/info.json").read_text())
    require(meta["fps"] == FPS and meta["total_episodes"] == 2, "Expected one pair")
    rows = pq.read_table(data / "data").sort_by("index")
    require(
        rows.num_rows
        == meta["total_frames"]
        == sum(e["frames"] for e in manifest["episodes"]),
        "Length mismatch",
    )
    for cam in LIFT_CAMERAS:
        require(
            any((data / "videos" / f"observation.images.{cam}").rglob("*.mp4")),
            "Missing video",
        )
    initial = []
    for i, (episode, task) in enumerate(zip(manifest["episodes"], TASKS, strict=True)):
        require(
            episode["seed"] == entry["seed"] and episode["task"] == task,
            "Unexpected task",
        )
        metrics = episode["metrics"]
        require(
            metrics["stable_grasp"]
            and not any(
                metrics[k]
                for k in (
                    "grasp_assist_used",
                    "collisions",
                    "ball_state_corrections",
                    "other_ball_contact_steps",
                    "limit_violations",
                )
            ),
            "Invalid demonstration",
        )
        group = rows.filter(rows["episode_index"].to_numpy() == i)
        n = episode["frames"]
        np.testing.assert_array_equal(group["frame_index"].to_numpy(), np.arange(n))
        np.testing.assert_array_equal(
            group[OBS_ENV_STATE].to_pylist(),
            np.tile(list(task_values(task).values()), (n, 1)),
        )
        with np.load(folder / f"episode-{i}/reference.npz") as refs:
            initial.append(refs["qpos"])
            np.testing.assert_array_equal(group[OBS_STATE].to_pylist(), refs["states"])
            np.testing.assert_array_equal(group[ACTION].to_pylist(), refs["actions"])
            np.testing.assert_allclose(
                group["timestamp"].to_numpy(), refs["times"], rtol=0, atol=1e-6
            )
    np.testing.assert_array_equal(*initial)
    # Compare rounded world coordinates offline, outside the training features.
    layout = manifest["episodes"][0]["initial_balls_xy_m"]
    require(
        layout == manifest["episodes"][1]["initial_balls_xy_m"], "Unpaired placement"
    )
    return {
        **entry,
        "frames": rows.num_rows,
        "dataset_bytes": sum(f.stat().st_size for f in data.rglob("*") if f.is_file()),
        "layout": layout,
    }


def collect(out):
    from cloud_three_camera import preflight
    from leforge.grasp_task import LIFT_CAMERAS

    preflight(LIFT_CAMERAS)
    from pilot_three_camera import record, require, source_hashes

    out.mkdir(parents=True, exist_ok=True)
    sources = source_hashes()
    contract = {
        "variant": "center",
        "pairs": plan(),
        "episodes_per_pair": 2,
        "sha256": sources,
        "camera_map": LIFT_CAMERAS,
        "stage": "capture_only",
    }
    path = out / "plan.json"
    if path.exists():
        require(json.loads(path.read_text()) == contract, "Cannot mix capture plans")
    else:
        write_json(path, contract)
    results = []
    placements = set()
    started = time.monotonic()
    for entry in contract["pairs"]:
        seed = entry["seed"]
        folder = out / str(seed)
        if folder.exists():
            require(
                json.loads((folder / "checksums.json").read_text())
                == file_hashes(folder),
                "Digest mismatch",
            )
            result = inspect_pair(folder, entry, sources)
        else:
            require(
                shutil.disk_usage(out).free > 512 * 1024**2, "Not enough free storage"
            )
            partial = out / f".partial-{seed}-{uuid4().hex}"
            record(partial, seed, lift_view=True, split=entry["split"])
            result = inspect_pair(partial, entry, sources)
            write_json(partial / "checksums.json", file_hashes(partial))
            partial.rename(folder)
        key = json.dumps(result["layout"], sort_keys=True)
        require(key not in placements, "Duplicate placement")
        placements.add(key)
        results.append(result)
        write_json(
            out / "progress.json",
            {"pairs": results, "elapsed_s": time.monotonic() - started},
        )
        print("CAPTURE", seed, entry["split"], len(results) * 2, flush=True)
        gc.collect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--collect",
        type=Path,
        help="Output directory on the provisioned cloud instance",
    )
    args = parser.parse_args()
    if args.collect is None:
        print(json.dumps(plan(), indent=2))
    else:
        import fcntl

        args.collect.mkdir(exist_ok=True, parents=True)
        with (args.collect / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            collect(args.collect.resolve())
