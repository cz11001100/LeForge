"""Backward differences are time-stamped at the newest sample in the stencil."""

from __future__ import annotations

import numpy as np


def differences(q: np.ndarray, dt: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if dt <= 0 or not np.isfinite(dt):
        raise ValueError("dt must be positive and finite")
    velocity = np.diff(q, axis=0) / dt
    acceleration = np.diff(velocity, axis=0) / dt
    jerk = np.diff(acceleration, axis=0) / dt
    return velocity, acceleration, jerk


def trajectory_metrics(
    q: np.ndarray, dt: float, boundaries: np.ndarray, radius: int = 11
) -> dict:
    """One episode, either commanded or measured joint positions [T, d].

    Boundaries index the first executed command from each subsequent chunk.
    A missing peak has no numerical value, including when there are no replans.
    """
    _, acceleration, jerk = differences(q, dt)
    near = np.zeros(len(q), dtype=bool)
    for b in boundaries:
        near[max(0, b - radius) : b + radius + 1] = True

    def peak(values: np.ndarray, order: int) -> float | None:
        selected = values[near[order:]]
        return float(np.linalg.norm(selected, axis=1).max()) if len(selected) else None

    jumps = np.linalg.norm(q[boundaries] - q[boundaries - 1], axis=1)
    norms = np.linalg.norm(jerk, axis=1)
    return {
        "mean_jump_rad": float(jumps.mean()) if len(jumps) else None,
        "boundary_peak_acc": peak(acceleration, 2),
        "boundary_peak_jerk": peak(jerk, 3),
        "mean_jerk": float(norms.mean()) if len(norms) else None,
        "jerk_energy": float(dt * np.sum(norms**2)) if len(norms) else None,
    }
