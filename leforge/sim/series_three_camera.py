"""Run one fixed, bounded set of 10 paired RGB checks on the provisioned GPU host."""

from __future__ import annotations

import argparse
import gc
import json
import os
import time
from pathlib import Path

from cloud_three_camera import preflight

SEEDS = range(1400001, 1400011)


def run(out):
    # Preflight checks active NVIDIA rendering before starting either the expert or the recorder.
    preflight()
    from pilot_three_camera import dump, record
    from verify_three_camera import verify

    out.mkdir(exist_ok=False, parents=True)
    started = time.monotonic()
    placements = set()
    rows = []
    dump(
        out / "plan.json",
        {
            "seeds": list(SEEDS),
            "variant": "center",
            "split": "pilot",
            "tasks_per_seed": 2,
        },
    )
    for seed in SEEDS:
        path = out / str(seed)
        t0 = time.monotonic()
        record(path, seed)
        recorded = time.monotonic()
        passed = verify(path)
        episodes = json.loads((path / "verification.json").read_text())["episodes"]
        a, b = episodes
        xy = a["replay"]["positions_cm"]
        key = json.dumps(xy, sort_keys=True)
        if xy != b["replay"]["positions_cm"] or key in placements:
            raise ValueError(f"Duplicate or unpaired reset at {seed}")
        placements.add(key)
        row = {
            "seed": seed,
            "strict": passed,
            "frames": sum(e["frames"] for e in episodes),
            "capture_s": recorded - t0,
            "verify_s": time.monotonic() - recorded,
        }
        rows.append(row)
        dump(
            out / "progress.tmp",
            {"pairs": rows, "elapsed_s": time.monotonic() - started},
        )
        os.replace(out / "progress.tmp", out / "progress.json")
        print("PAIR", json.dumps(row), flush=True)
        gc.collect()
    return all(row["strict"] for row in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    raise SystemExit(0 if run(parser.parse_args().out.resolve()) else 1)
