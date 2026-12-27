"""Optional, headless plotting. All plotted values come from computations or logs."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .analytic import DT, TIME
from .core import METHODS, weights
from .metrics import differences

COLORS = {
    "motion": "#555C68",
    "raw": "#C25330",
    "full": "#006C75",
    "linear": "#946229",
    "cubic": "#4665B0",
    "quintic": "#8553A1",
}
LABELS = {
    "motion": "Motion",
    "raw": "Raw",
    "full": "Full",
    "linear": "Linear",
    "cubic": "Cubic",
    "quintic": "Quintic",
}
STYLE = {
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.edgecolor": "#C3CDD4",
    "axes.grid": True,
    "axes.axisbelow": True,
    "grid.color": "#ECF0F2",
    "axes.labelcolor": "#334757",
    "axes.titlecolor": "#183246",
    "axes.titleweight": "bold",
    "axes.titlepad": 10,
    "xtick.color": "#475C68",
    "ytick.color": "#475C68",
    "lines.linewidth": 2,
    "legend.frameon": False,
    "font.size": 10,
    "figure.constrained_layout.use": True,
}


def _save(fig, out: Path, name: str) -> None:
    fig.savefig(out / f"{name}.png", dpi=165, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


@plt.rc_context(STYLE)
def plot_analytic(out: Path, paths: dict, scan: list[dict]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
    s = np.linspace(0, 1, 301)
    derivatives = {
        "linear": np.ones_like(s),
        "cubic": 6 * s * (1 - s),
        "quintic": 30 * s**2 * (1 - s) ** 2,
    }
    for method, derivative in derivatives.items():
        axes[0].plot(s, weights(s, method), color=COLORS[method], label=LABELS[method])
        axes[1].plot(s, derivative, color=COLORS[method])
    for ax, title in zip(axes, ["Blend weight  E(s)", "Weight derivative  dE/ds"]):
        ax.set(title=title, xlabel="Normalized time  s", xlim=(0, 1))
    axes[0].legend()
    _save(fig, out, "fig2_weights")

    def boundary_plot(ax, order, limits, title, units):
        ax.axvline(0, ls=":", color="#768494", lw=1)
        ax.axvspan(0, 5 * DT, color=COLORS["full"], alpha=0.06)
        for name in ("raw", "full"):
            q = paths[name]
            signal = q if order == 0 else differences(q, DT)[order - 1]
            ax.plot(
                TIME[order:],
                signal,
                color=COLORS[name],
                label=LABELS[name],
                ls="--" if name == "full" else "-",
            )
        ax.set(xlim=limits, title=title, ylabel=units)

    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
    for ax, xlim, ylim, title in zip(
        axes,
        [(-0.2, 0.4), (-0.04, 0.14)],
        [(-0.1, 0.4), (-0.03, 0.25)],
        ["Joint command", "Transition window  (K = 5)"],
    ):
        boundary_plot(ax, 0, xlim, title, "Position (rad)")
        ax.set(ylim=ylim, xlabel="Time from last old command (s)")
    axes[0].legend()
    _save(fig, out, "fig3_position")

    fig, axes = plt.subplots(3, 1, figsize=(8, 7), sharex=True)
    for order, (ax, title, units) in enumerate(
        zip(axes, ["Velocity", "Acceleration", "Jerk"], ["rad/s", "rad/s²", "rad/s³"]),
        1,
    ):
        boundary_plot(ax, order, (-0.08, 0.26), title, units)
    axes[0].legend()
    axes[-1].set_xlabel("Time from last old command (s)")
    _save(fig, out, "fig4_kinematics")

    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
    for ax, metric, title, units, color in zip(
        axes,
        ["peak_jerk", "mean_offset_rad"],
        ["Peak absolute jerk", "Mean absolute command offset"],
        ["rad/s³", "rad"],
        [COLORS["full"], COLORS["cubic"]],
    ):
        ax.plot(
            [row["k"] for row in scan],
            [row[metric] for row in scan],
            marker="o",
            color=color,
        )
        ax.set(xlabel="Fixed K (steps)", ylabel=units, title=title, xticks=range(2, 11))
        ax.set_ylim(bottom=0)
    _save(fig, out, "fig7_window_scan")


@plt.rc_context(STYLE)
def plot_benchmark(out: Path, rows: list[dict], meta: dict) -> None:
    """Show overlapping success rates as cells, preserving every measured value."""
    methods = [m for m in METHODS if any(r["method"] == m for r in rows)]
    sigmas = sorted({float(r["sigma_rad"]) for r in rows})
    fig, (success, command, actual) = plt.subplots(1, 3, figsize=(14, 4.5))
    scene = {"scripted_6r": "Scripted 6R arm", "so101_act": "SO-101 with ACT"}.get(
        meta["backend"], meta["backend"]
    )
    fig.suptitle(
        f"{scene}   /   MuJoCo   /   {meta['episodes_per_group']} trials per group",
        color="#334757",
    )
    success.set(title="Grasp success (%)", xlabel="Observation noise (rad)")
    success.set_xticks(range(len(sigmas)), labels=[f"{s:g}" for s in sigmas])
    success.set_yticks(range(len(methods)), labels=[LABELS[m] for m in methods])
    for name, label in zip(methods, success.get_yticklabels()):
        label.set_color(COLORS[name])
        label.set_weight("bold")
    success.grid(False)
    matrix = np.full((len(methods), len(sigmas)), np.nan)
    for r in rows:
        i, j = methods.index(r["method"]), sigmas.index(float(r["sigma_rad"]))
        rate = float(r["success_rate"])
        matrix[i, j] = rate
        success.text(
            j,
            i,
            f"{100 * rate:.4g}",
            color="white" if rate > 0.6 else "#142F41",
            ha="center",
            va="center",
        )
    for i, j in np.argwhere(np.isnan(matrix)):
        success.text(j, i, "—", ha="center", va="center", color="#768494")
    success.imshow(
        matrix, vmin=0, vmax=1, cmap="Blues", aspect="auto", interpolation="nearest"
    )
    for ax, key, title in [
        (command, "cmd_boundary_peak_jerk_mean", "Peak jerk of commands"),
        (actual, "actual_boundary_peak_jerk_mean", "Peak jerk of measured joints"),
    ]:
        for name in methods:
            group = sorted(
                (r for r in rows if r["method"] == name and r[key]),
                key=lambda r: float(r["sigma_rad"]),
            )
            if group:
                ax.plot(
                    [float(r["sigma_rad"]) for r in group],
                    [float(r[key]) for r in group],
                    color=COLORS[name],
                    marker="o",
                    label=LABELS[name],
                    markersize=4,
                )
        ax.set(title=title, xlabel="Observation noise (rad)", ylabel="rad/s³")
        ax.set_ylim(bottom=0)
        ax.ticklabel_format(axis="x", style="plain", useOffset=False)
    if actual.lines:
        actual.legend(fontsize=9, ncol=2)
    _save(fig, out, "grasp_comparison")
