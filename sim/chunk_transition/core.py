"""Joint-position chunk transitions. All arm angles are in radians."""

from __future__ import annotations

from dataclasses import dataclass
from math import floor, isfinite

import numpy as np

BASELINES = ("raw", "linear", "cubic", "quintic", "full")
METHODS = (*BASELINES, "motion")  # Table 6 adds motion extrapolation with a fixed K.


@dataclass(frozen=True)
class Window:
    minimum: int = 2
    maximum: int = 8
    gain: float = 20.0
    fixed: int = 5

    def __post_init__(self) -> None:
        if not all(
            isinstance(n, int) and n >= 1
            for n in (self.minimum, self.maximum, self.fixed)
        ):
            raise ValueError("Window lengths must be positive integers")
        if self.maximum < self.minimum or not isfinite(self.gain) or self.gain < 0:
            raise ValueError("Require maximum >= minimum and finite gain >= 0")

    def adaptive(self, distance: float) -> int:
        # Eq. 11, with the rounding convention in section 4.2.
        return floor(min(self.maximum, self.minimum + self.gain * distance))


@dataclass(frozen=True)
class Transition:
    commands: np.ndarray
    distance: float  # raw discrepancy before blending (rad)
    k: int


def weights(s: np.ndarray, method: str) -> np.ndarray:
    """Eqs. 2, 4 and 7 on the normalized time grid."""
    if method == "linear":
        return s
    if method == "cubic":
        return s**2 * (3 - 2 * s)
    if method in ("quintic", "motion", "full"):
        return s**3 * (10 + s * (6 * s - 15))
    raise ValueError(f"No blend weights for {method!r}")


def blend_chunk(
    chunk: np.ndarray,
    executed: np.ndarray | None = None,
    method: str = "full",
    window: Window = Window(),
) -> Transition:
    """Blend an [H, d] prediction against the last two *sent* targets.

    Call once per replan. Keep the executed prefix after any controller clipping
    for the next invocation. Only pass arm joints, never gripper percentages.
    """
    if method not in METHODS:
        raise ValueError(f"Unknown method {method!r}, choose from {METHODS}")
    out = np.array(chunk, dtype=float, copy=True)
    if out.ndim != 2 or not out.size or not np.isfinite(out).all():
        raise ValueError("Expected finite nonempty joint targets [H, d]")
    if executed is None:
        return Transition(out, 0.0, 0)
    history = np.asarray(executed, dtype=float)
    if (
        history.ndim != 2
        or history.shape[1] != out.shape[1]
        or not np.isfinite(history[-2:]).all()
    ):
        raise ValueError("Executed targets must have shape [N, d] and a finite tail")
    if not len(history):
        return Transition(out, 0.0, 0)
    last = history[-1]
    distance = float(np.linalg.norm(out[0] - last))
    if method == "raw":
        return Transition(out, distance, 0)
    k = min(len(out), window.adaptive(distance) if method == "full" else window.fixed)
    steps = np.arange(1, k + 1, dtype=float)[:, None]
    reference = last
    if method in ("motion", "full") and len(history) >= 2:
        # Eqs. 8-10 at a constant sample period: dt * v_old = q[-1] - q[-2].
        reference = last + steps * (last - history[-2])
    alpha = weights(steps / k, method)
    out[:k] = (1 - alpha) * reference + alpha * out[:k]
    return Transition(out, distance, k)
