"""Manual joint-slider teleoperation for the simulated SO-101.

Targets arrive over HTTP in the robot's action units (degrees for the five arm
joints, 0-100 for the gripper). They are slewed inside the 30 Hz control loop
so dragging a slider across its full range moves the MuJoCo actuators smoothly
instead of snapping the arm.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from pathlib import Path
from typing import Any

from .keyboard_ee import SO101_MOTOR_NAMES, TELEOP_MODE_JOINT_SLIDERS

logger = logging.getLogger(__name__)

GRIPPER = "gripper"
# Per-tick caps at 30 Hz: 180 deg/s for the arm, 150 units/s for the gripper.
DEFAULT_JOINT_STEP_DEG = 6.0
DEFAULT_GRIPPER_STEP = 5.0
# Action-unit bounds matching leforge/leforge/sim/so101-tabletop-mujoco/layout.json after
# subtracting joint_offsets_deg; used when the scene layout cannot be read.
FALLBACK_LIMITS: dict[str, tuple[float, float]] = {
    "shoulder_pan": (-109.27, 110.73),
    "shoulder_lift": (-119.32, 100.68),
    "elbow_flex": (-82.72, 110.88),
    "wrist_flex": (-99.14, 120.86),
    "wrist_roll": (-157.13, 162.87),
    GRIPPER: (0.0, 100.0),
}
FALLBACK_HOME: dict[str, float] = {
    "shoulder_pan": -4.66,
    "shoulder_lift": -102.73,
    "elbow_flex": 91.82,
    "wrist_flex": 72.48,
    "wrist_roll": -2.68,
    GRIPPER: 36.22,
}
UNIT_DEG = "deg"
UNIT_PERCENT = "percent"


def _read_layout(scene_dir: str | Path | None) -> dict[str, Any]:
    if not scene_dir:
        return {}
    try:
        path = Path(str(scene_dir))
        if not path.is_dir():
            return {}
        data = json.loads((path / "layout.json").read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def layout_joint_limits(scene_dir: str | Path | None) -> dict[str, tuple[float, float]] | None:
    """Effective ``<motor>.pos`` bounds from a local scene's layout.json."""
    layout = _read_layout(scene_dir)
    arm = layout.get("arm") or {}
    limits = arm.get("limits_deg") or {}
    offsets = list(arm.get("joint_offsets_deg") or [])
    out: dict[str, tuple[float, float]] = {GRIPPER: (0.0, 100.0)}
    for index, name in enumerate(SO101_MOTOR_NAMES):
        if name == GRIPPER:
            continue
        if name not in limits:
            return None
        low, high = limits[name]
        offset = float(offsets[index]) if index < len(offsets) else 0.0
        out[name] = (float(low) - offset, float(high) - offset)
    return out


def layout_home(scene_dir: str | Path | None) -> dict[str, float] | None:
    layout = _read_layout(scene_dir)
    values = (layout.get("arm") or {}).get("home_deg")
    if not isinstance(values, list) or len(values) != len(SO101_MOTOR_NAMES):
        return None
    try:
        return {name: float(value) for name, value in zip(SO101_MOTOR_NAMES, values, strict=True)}
    except (TypeError, ValueError):
        return None


def scene_joint_limits(robot) -> dict[str, tuple[float, float]] | None:
    """Effective ``<motor>.pos`` bounds of a local SimRobot scene, if known."""
    hub_path = getattr(getattr(getattr(robot, "config", None), "env", None), "hub_path", None)
    return layout_joint_limits(hub_path)


def _builtin_scene_dir() -> Path | None:
    try:
        from .sim_runtime import builtin_scene_dir

        return builtin_scene_dir()
    except Exception:
        return None


def _clamp(name: str, value: float, limits: dict[str, tuple[float, float]]) -> float:
    low, high = limits.get(name, (-360.0, 360.0))
    return float(min(high, max(low, value)))


def resolve_joint_limits(robot=None) -> dict[str, tuple[float, float]]:
    if robot is not None:
        limits = scene_joint_limits(robot)
        if limits:
            return limits
    limits = layout_joint_limits(_builtin_scene_dir())
    return limits or dict(FALLBACK_LIMITS)


def resolve_home(robot=None) -> dict[str, float]:
    hub_path = getattr(getattr(getattr(robot, "config", None), "env", None), "hub_path", None)
    limits = resolve_joint_limits(robot)
    home = layout_home(hub_path) or layout_home(_builtin_scene_dir()) or FALLBACK_HOME
    return {name: _clamp(name, float(home[name]), limits) for name in SO101_MOTOR_NAMES}


def joint_control_payload(robot=None) -> dict[str, Any]:
    """Slider bounds and home pose in the robot's action units."""
    limits = resolve_joint_limits(robot)
    home = resolve_home(robot)
    return {
        "joints": [
            {
                "name": name,
                "min": round(limits[name][0], 2),
                "max": round(limits[name][1], 2),
                "unit": UNIT_PERCENT if name == GRIPPER else UNIT_DEG,
            }
            for name in SO101_MOTOR_NAMES
        ],
        "home": {name: round(home[name], 2) for name in SO101_MOTOR_NAMES},
    }


class JointSliderTeleop:
    """Thread-safe bridge between HTTP slider targets and the control loop."""

    name = TELEOP_MODE_JOINT_SLIDERS

    def __init__(self, robot=None, limits: dict[str, tuple[float, float]] | None = None):
        self._robot = robot
        self._limits = limits or resolve_joint_limits(robot)
        self._lock = threading.Lock()
        self._targets: dict[str, float] = {}
        self._cmd: dict[str, float] = {}
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        self._connected = True
        self.sync_from_observation()

    def disconnect(self) -> None:
        self._connected = False

    def configure(self) -> None:
        pass

    def _observe(self) -> dict[str, float]:
        if self._robot is None:
            return {}
        try:
            obs = self._robot.get_observation()
        except Exception as exc:
            logger.warning("Joint slider control could not read the simulated pose: %s", exc)
            return {}
        out: dict[str, float] = {}
        for name in SO101_MOTOR_NAMES:
            key = f"{name}.pos"
            if key in obs:
                value = float(obs[key])
                if math.isfinite(value):
                    out[name] = value
        return out

    def sync_from_observation(self, observation: dict[str, float] | None = None) -> None:
        values = observation if observation is not None else self._observe()
        with self._lock:
            for name in SO101_MOTOR_NAMES:
                if name in values:
                    value = _clamp(name, float(values[name]), self._limits)
                    self._cmd[name] = value
                    self._targets[name] = value
            # A motor missing from the observation starts at zero so every
            # action still carries the keys the simulator expects.
            for name in SO101_MOTOR_NAMES:
                self._cmd.setdefault(name, _clamp(name, 0.0, self._limits))
                self._targets.setdefault(name, self._cmd[name])

    def reset(self) -> None:
        self.sync_from_observation()

    def set_targets(self, values: dict[str, float]) -> dict[str, float]:
        if not values:
            raise ValueError("No joint targets were provided.")
        clean: dict[str, float] = {}
        for name, raw in values.items():
            if name not in SO101_MOTOR_NAMES:
                raise ValueError(
                    f"Unknown joint {name!r}; expected one of {', '.join(SO101_MOTOR_NAMES)}."
                )
            value = float(raw)
            if not math.isfinite(value):
                raise ValueError(f"Joint {name!r} target must be a finite number.")
            clean[name] = _clamp(name, value, self._limits)
        with self._lock:
            for name in SO101_MOTOR_NAMES:
                self._cmd.setdefault(name, _clamp(name, 0.0, self._limits))
                if name in clean:
                    self._targets[name] = clean[name]
                else:
                    self._targets.setdefault(name, self._cmd[name])
            return {name: self._targets[name] for name in SO101_MOTOR_NAMES}

    def get_action(self) -> dict[str, float]:
        with self._lock:
            action: dict[str, float] = {}
            for name in SO101_MOTOR_NAMES:
                cmd = self._cmd.get(name, _clamp(name, 0.0, self._limits))
                target = self._targets.get(name, cmd)
                step = DEFAULT_GRIPPER_STEP if name == GRIPPER else DEFAULT_JOINT_STEP_DEG
                delta = target - cmd
                if abs(delta) > step:
                    delta = math.copysign(step, delta)
                cmd = _clamp(name, cmd + delta, self._limits)
                self._cmd[name] = cmd
                action[f"{name}.pos"] = cmd
            return action
