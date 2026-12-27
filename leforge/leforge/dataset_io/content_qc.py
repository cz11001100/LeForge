"""Streaming content diagnostics for the mapped, decoded samples before encoding."""

from __future__ import annotations

from typing import Any

import numpy as np

from .common import Episode
from .profile import ContentChecks


def image_quality(rgb: np.ndarray, cfg: ContentChecks) -> tuple[float, float | None]:
    """Return brightness and optional Laplacian variance for RGB input."""
    import cv2

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    mean = float(gray.mean())
    if cfg.blur_variance is None or (cfg.black_mean is not None and mean <= cfg.black_mean):
        return mean, None
    return mean, float(cv2.Laplacian(gray, cv2.CV_64F).var())


class ContentReport:
    def __init__(self, settings: ContentChecks):
        self.settings = settings
        self.counts = {"black": 0, "blur": 0, "action_jump": 0}
        self.samples: list[dict[str, Any]] = []
        self.images_checked = 0
        self.action_pairs_checked = 0

    def _flag(self, kind: str, episode: int, frame: int, value: float, **details) -> None:
        self.counts[kind] += 1
        if len(self.samples) < 20:
            self.samples.append(
                {
                    "kind": kind,
                    "episode": episode,
                    "frame": frame,
                    "value": round(value, 4),
                    **details,
                }
            )

    def add(self, episode: Episode) -> None:
        cfg = self.settings
        if cfg.action_jump is not None:
            delta = np.abs(np.diff(episode.action.astype(np.float64), axis=0))
            self.action_pairs_checked += len(delta)
            for idx in np.flatnonzero((delta > cfg.action_jump).any(axis=1)):
                col = int(delta[idx].argmax())
                self._flag("action_jump", episode.index, int(idx + 1), float(delta[idx, col]), column=col)
        if cfg.black_mean is None and cfg.blur_variance is None:
            return

        for camera, frames in episode.images.items():
            for idx in range(0, len(frames), cfg.image_stride):
                mean, variance = image_quality(frames[idx], cfg)
                self.images_checked += 1
                if cfg.black_mean is not None and mean <= cfg.black_mean:
                    self._flag("black", episode.index, idx, mean, camera=camera)
                elif variance is not None and variance < cfg.blur_variance:
                    self._flag("blur", episode.index, idx, variance, camera=camera)

    def summary(self) -> dict:
        return {
            "counts": self.counts,
            "samples": self.samples,
            "images_checked": self.images_checked,
            "action_pairs_checked": self.action_pairs_checked,
        }
