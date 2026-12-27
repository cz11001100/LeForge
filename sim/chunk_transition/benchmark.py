"""Paired, closed-loop evaluation shared by the MuJoCo backends."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from .core import BASELINES, Window, blend_chunk
from .metrics import trajectory_metrics
from .results import write_csv


class Backend(Protocol):
    name: str
    shapes: tuple[str, ...]
    grip_unit: str

    def reset(self, seed: int, shape: str) -> np.ndarray:
        """Return the initial arm state in radians."""
        ...

    def predict(
        self, step: int, observation: np.ndarray, horizon: int
    ) -> tuple[np.ndarray, np.ndarray]:
        """Return absolute arm targets [H, d] in radians and gripper targets [H]."""
        ...

    def step(
        self, target: np.ndarray, grip: float
    ) -> tuple[np.ndarray, np.ndarray, float, bool]:
        """Return sent target, resulting state, lift in metres, gripper-object contact."""
        ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class ProtocolConfig:
    dt: float = 0.02
    horizon: int = 32
    replan: int = 8
    window: Window = field(default_factory=Window)
    max_steps: int = 750
    lift_m: float = 0.10
    hold_s: float = 2.0
    drop_m: float = 0.03
    boundary_radius: int = 11

    def __post_init__(self) -> None:
        if not 1 <= self.replan <= self.horizon or self.dt <= 0 or self.max_steps < 1:
            raise ValueError("Require 1 <= R <= H, dt > 0 and at least one step")


@dataclass
class Hold:
    """Track elapsed time above threshold and the largest drop since first crossing."""

    cfg: ProtocolConfig
    start: int | None = None
    peak: float | None = None

    def update(self, step: int, lift: float) -> str | None:
        if self.peak is not None and self.peak - lift > self.cfg.drop_m + 1e-12:
            return "drop"
        if lift < self.cfg.lift_m:
            self.start = None
            return None
        if self.start is None:
            self.start = step
        self.peak = max(lift, self.peak if self.peak is not None else lift)
        if (step - self.start) * self.cfg.dt >= self.cfg.hold_s:
            return "success"
        return None


def run_episode(
    backend: Backend,
    cfg: ProtocolConfig,
    seed: int,
    shape: str,
    sigma: float,
    method: str,
    trace: Path,
) -> dict:
    q = backend.reset(seed, shape)
    # A separate stream keeps observation noise independent of scene initialization.
    rng = np.random.default_rng([seed, 1])
    limit, dim = cfg.max_steps, len(q)
    sent = np.empty((limit, dim))
    actual = np.empty_like(sent)
    raw = np.empty_like(sent)
    observed = []
    grip = np.empty(limit)
    lift = np.empty(limit)
    contact = np.empty(limit, dtype=bool)
    k = np.zeros(limit, dtype=int)
    distance = np.zeros(limit)
    hold = Hold(cfg)
    outcome = None

    for step in range(limit):
        i = step % cfg.replan
        if i == 0:
            noisy = q + sigma * rng.standard_normal(dim)
            observed.append(noisy)
            chunk, jaws = backend.predict(step, noisy, cfg.horizon)
            if (
                chunk.shape != (cfg.horizon, dim)
                or jaws.shape != (cfg.horizon,)
                or not np.isfinite(jaws).all()
            ):
                raise ValueError(
                    "Expected arm [H, d] and finite gripper [H] predictions"
                )
            result = blend_chunk(chunk, sent[:step], method, cfg.window)
            k[step], distance[step] = result.k, result.distance
        raw[step], grip[step] = chunk[i], jaws[i]
        sent[step], actual[step], lift[step], contact[step] = backend.step(
            result.commands[i], jaws[i]
        )
        q = actual[step]
        if (
            not np.isfinite(q).all()
            or not np.isfinite(lift[step])
            or not np.isfinite(sent[step]).all()
        ):
            raise FloatingPointError(
                f"Non-finite simulation state at seed={seed}, step={step}"
            )
        outcome = hold.update(step, lift[step])
        if outcome:
            break

    n = step + 1
    boundaries = np.arange(cfg.replan, n, cfg.replan)
    elapsed = n * cfg.dt
    outcome = outcome or ("timeout" if elapsed >= 15 else "truncated")
    np.savez_compressed(
        trace,
        time_s=np.arange(1, n + 1) * cfg.dt,
        boundaries=boundaries,
        q_raw=raw[:n],
        q_cmd=sent[:n],
        q_actual=actual[:n],
        q_observed=np.asarray(observed),
        gripper=grip[:n],
        lift_m=lift[:n],
        contact=contact[:n],
        k=k[:n],
        distance_rad=distance[:n],
    )
    row = {
        "method": method,
        "sigma_rad": sigma,
        "seed": seed,
        "shape": shape,
        "outcome": outcome,
        "steps": n,
        "max_lift_m": float(lift[:n].max()),
        "completion_s": elapsed if outcome == "success" else None,
        "trace": f"traces/{trace.name}",
    }
    for prefix, values in (("cmd", sent[:n]), ("actual", actual[:n])):
        metrics = trajectory_metrics(values, cfg.dt, boundaries, cfg.boundary_radius)
        row.update({f"{prefix}_{key}": value for key, value in metrics.items()})
    return row


def summarize(rows: list[dict]) -> dict:
    successes = sum(row["outcome"] == "success" for row in rows)
    summary = {
        "method": rows[0]["method"],
        "sigma_rad": rows[0]["sigma_rad"],
        "episodes": len(rows),
        "successes": successes,
        "success_rate": successes / len(rows),
    }
    for key in rows[0]:
        if key == "completion_s" or key.startswith(("cmd_", "actual_")):
            values = [row[key] for row in rows if row[key] is not None]
            summary[f"{key}_mean"] = float(np.mean(values)) if values else None
            summary[f"{key}_std"] = float(np.std(values)) if values else None
    return summary


def paper_groups() -> list[tuple[str, float]]:
    # Tables 4-5 plus the only additional condition in Table 6.
    return [(m, s) for s in (0.0, 0.005, 0.01, 0.02, 0.05) for m in BASELINES] + [
        ("motion", 0.0)
    ]


def run(
    backend: Backend,
    cfg: ProtocolConfig,
    out: Path,
    groups: list[tuple[str, float]],
    episodes: int,
    start_seed: int,
    checkpoint: Path | None = None,
) -> None:
    import mujoco

    traces = out / "traces"
    traces.mkdir(parents=True, exist_ok=False)
    metadata = {
        "backend": backend.name,
        "shapes": backend.shapes,
        "gripper": backend.grip_unit,
        "checkpoint": str(checkpoint) if checkpoint else None,
        "protocol": asdict(cfg),
        "groups": groups,
        "episodes_per_group": episodes,
        "start_seed": start_seed,
        "numpy": np.__version__,
        "mujoco": mujoco.__version__,
    }
    (out / "config.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    rows, summaries = [], []
    for method, sigma in groups:
        group = []
        for index in range(episodes):
            seed = start_seed + index
            shape = backend.shapes[index % len(backend.shapes)]
            trace = traces / f"{method}_sigma{sigma}_seed{seed}_{shape}.npz"
            group.append(run_episode(backend, cfg, seed, shape, sigma, method, trace))
        rows.extend(group)
        summary = summarize(group)
        summaries.append(summary)
        print(
            f"{method:9} sigma={sigma:g}    {summary['successes']}/{episodes} successful",
            flush=True,
        )
        write_csv(out / "episodes.csv", rows)
        write_csv(out / "summary.csv", summaries)
