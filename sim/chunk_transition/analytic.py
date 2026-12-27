"""Deterministic single-joint experiment (section 4.2) and Fig. 7 scan."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .core import BASELINES, Window, blend_chunk
from .metrics import differences
from .results import write_csv

DT = 0.02
TIME = np.arange(-20, 41) * DT
OLD = 0.4 * TIME[TIME <= 0]
NEW = 0.16 + 0.55 * TIME[TIME > 0]


def single_joint(method: str, fixed: int = 5) -> tuple[dict, np.ndarray]:
    result = blend_chunk(
        NEW[:, None], OLD[:, None], method, Window(maximum=10, fixed=fixed)
    )
    new = result.commands[:, 0]
    q = np.concatenate([OLD, new])
    _, acceleration, jerk = differences(q, DT)
    return {
        "method": method,
        "k": result.k,
        "distance_rad": result.distance,
        "first_step_rad": abs(new[0] - OLD[-1]),
        "peak_acc": np.abs(acceleration).max(),
        "peak_jerk": np.abs(jerk).max(),
        "mean_offset_rad": np.abs(new - NEW).mean(),
    }, q


def run(out: Path, plot: bool) -> None:
    out.mkdir(parents=True, exist_ok=True)
    table, paths = [], {}
    print("method      K    first step    peak acc    peak jerk    mean offset")
    for name in BASELINES:
        row, paths[name] = single_joint(name)
        table.append(row)
        print(
            f"{name:9} {row['k']:3}    {row['first_step_rad']:10.4f}    {row['peak_acc']:8.2f}"
            f"    {row['peak_jerk']:9.2f}    {row['mean_offset_rad']:11.5f}"
        )
    # Keep the extrapolated reference, varying only window length.
    scan = [single_joint("motion", k)[0] for k in range(2, 11)]
    write_csv(out / "table3.csv", table)
    write_csv(out / "window_scan.csv", scan)
    write_csv(
        out / "commands.csv",
        [
            {"time_s": t, **{name: q[i] for name, q in paths.items()}}
            for i, t in enumerate(TIME)
        ],
    )
    if plot:
        from .figures import plot_analytic

        plot_analytic(out, paths, scan)
