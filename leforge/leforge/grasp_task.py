"""Explicit instruction inputs for the tabletop three-camera ACT experiments."""

from __future__ import annotations

import json
from pathlib import Path

from lerobot.utils.constants import OBS_ENV_STATE

from .sim_runtime import DEFAULT_TABLETOP_CAMERAS

TASKS = ("grasp the red ball", "grasp the blue ball")
TARGET_NAMES = ("target_red", "target_blue")
TASK_SCHEMA = {"version": 1, "feature": OBS_ENV_STATE, "names": list(TARGET_NAMES), "tasks": list(TASKS)}
LIFT_CAMERAS = {**DEFAULT_TABLETOP_CAMERAS, "side": "front_lift"}
LIFT_SCHEMA = {**TASK_SCHEMA, "version": 2, "cameras": LIFT_CAMERAS}


def task_feature() -> dict:
    return {"dtype": "float32", "shape": (2,), "names": list(TARGET_NAMES)}


def task_values(task: str) -> dict[str, float]:
    """Only the requested instruction determines these inputs, including during inference."""
    if task not in TASKS:
        raise ValueError(f"Unsupported ball grasp instruction: {task!r}")
    return {name: float(task == text) for name, text in zip(TARGET_NAMES, TASKS, strict=True)}


def checkpoint_task_inputs(path: Path, config, env_kwargs: dict, task: str) -> dict[str, float]:
    """Opt in explicitly, since other policies may use the same two dimensions for different data."""
    marker = path / "grasp_task.json"
    if not marker.is_file():
        return {}
    schema = json.loads(marker.read_text(encoding="utf-8"))
    if schema not in (TASK_SCHEMA, LIFT_SCHEMA):
        raise ValueError("Invalid grasp_task.json instruction schema")
    cameras = schema.get("cameras", DEFAULT_TABLETOP_CAMERAS)
    if (
        config.type != "act"
        or config.env_state_feature is None
        or tuple(config.env_state_feature.shape) != (2,)
        or set(config.image_features) != {f"observation.images.{name}" for name in DEFAULT_TABLETOP_CAMERAS}
        or env_kwargs.get("cameras") not in (DEFAULT_TABLETOP_CAMERAS, cameras)
        or set(env_kwargs.get("camera_fovy") or {}).intersection(cameras.values())
        or env_kwargs.get("instruction") != task
        or env_kwargs.get("grasp_assist")
    ):
        raise ValueError("Expected unassisted three-camera ACT with a matching task and two target inputs")
    inputs = task_values(task)
    # Bind the checkpoint's optical view before SimRobot constructs its environment.
    env_kwargs["cameras"] = dict(cameras)
    return inputs
