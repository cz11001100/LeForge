"""Direct per-joint keyboard teleoperation for the SO-101.

Every key belongs to exactly one joint. Besides the four arrow keys, all keys
stay in the compact QWER/ASDF cluster:

``←/→`` shoulder_pan, ``↓/↑`` shoulder_lift, ``A/D`` elbow_flex,
``S/W`` wrist_flex, ``Q/E`` wrist_roll, ``F/R`` gripper.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from lerobot.processor import (
    ProcessorStepRegistry,
    RobotAction,
    RobotActionProcessorStep,
    RobotObservation,
    RobotProcessorPipeline,
    TransitionKey,
)
from lerobot.processor.converters import (
    robot_action_observation_to_transition,
    transition_to_robot_action,
)
from lerobot.teleoperators.config import TeleoperatorConfig
from lerobot.teleoperators.keyboard import KeyboardTeleop, KeyboardTeleopConfig
from lerobot.utils.decorators import check_if_not_connected

try:
    from pynput import keyboard
except Exception:  # pragma: no cover - no graphical session
    keyboard = None

from .keyboard_ee import SO101_MOTOR_NAMES, TELEOP_MODE_KEYBOARD_JOINT

logger = logging.getLogger(__name__)


@TeleoperatorConfig.register_subclass("keyboard_joint")
@dataclass
class KeyboardJointTeleopConfig(KeyboardTeleopConfig):
    """Direct joint keyboard teleoperation; needs no calibration."""


class KeyboardJointTeleop(KeyboardTeleop):
    config_class = KeyboardJointTeleopConfig
    name = TELEOP_MODE_KEYBOARD_JOINT

    def __init__(self, config: KeyboardJointTeleopConfig):
        super().__init__(config)
        # Monotonic press counter per key. `current_pressed` keeps released
        # keys forever, and resolving only by that dictionary's insertion
        # order let a once-used opposite key permanently shadow the other
        # direction (a released key wrote 0 over the held one), so reversing
        # out of a joint limit did nothing. Recency fixes that.
        self._press_seq = 0
        self._press_order: dict = {}

    def _on_press(self, key):
        char = getattr(key, "char", None)
        norm = char if isinstance(char, str) else key
        self._press_seq += 1
        self._press_order[norm] = self._press_seq
        self.event_queue.put((norm, True))

    def _on_release(self, key):
        # ESC belongs to the web UI, exactly as in LeForgeKeyboardEE.
        char = getattr(key, "char", None)
        self.event_queue.put((char if isinstance(char, str) else key, False))

    @property
    def action_features(self) -> dict:
        return {f"{name}.delta": float for name in SO101_MOTOR_NAMES}

    @check_if_not_connected
    def get_action(self) -> RobotAction:
        self._drain_pressed_keys()
        delta = dict.fromkeys(SO101_MOTOR_NAMES, 0.0)
        order = getattr(self, "_press_order", {})
        held = [key for key, pressed in self.current_pressed.items() if pressed]
        # Most recently pressed key wins when both directions are held.
        for key in sorted(held, key=lambda k: order.get(k, 0)):
            if keyboard is not None:
                if key == keyboard.Key.left:
                    delta["shoulder_pan"] = -1.0
                    continue
                if key == keyboard.Key.right:
                    delta["shoulder_pan"] = 1.0
                    continue
                if key == keyboard.Key.down:
                    delta["shoulder_lift"] = -1.0
                    continue
                if key == keyboard.Key.up:
                    delta["shoulder_lift"] = 1.0
                    continue
            char = key.lower() if isinstance(key, str) else None
            if char == "a":
                delta["elbow_flex"] = -1.0
            elif char == "d":
                delta["elbow_flex"] = 1.0
            elif char == "s":
                delta["wrist_flex"] = -1.0
            elif char == "w":
                delta["wrist_flex"] = 1.0
            elif char == "q":
                delta["wrist_roll"] = -1.0
            elif char == "e":
                delta["wrist_roll"] = 1.0
            elif char == "f":
                delta["gripper"] = -1.0
            elif char == "r":
                delta["gripper"] = 1.0
        return {f"{name}.delta": value for name, value in delta.items()}


def make_keyboard_joint_teleop() -> KeyboardJointTeleop:
    return KeyboardJointTeleop(KeyboardJointTeleopConfig(id="leforge_keyboard_joint"))


@ProcessorStepRegistry.register("leforge_keyboard_joint_delta_to_target")
@dataclass
class KeyboardJointDeltaToTarget(RobotActionProcessorStep):
    """Integrate key deltas into joint targets, starting slow and speeding up.

    A joint pinned at a constant 2° per control tick (60°/s at 30 Hz) ran out
    of travel within a second of holding a key, and with several joints at
    their limits the arm seemed dead. Holding a key now starts at a fine
    nudge and ramps to full speed after ~2/3 s, so taps stay precise while
    long presses still cross the workspace.
    """

    joint_step_deg: float = 0.4
    joint_step_max_deg: float = 2.0
    gripper_step: float = 1.0
    gripper_step_max: float = 3.0
    ramp_ticks: int = 20
    # A jump this large between the held target and the measured joint means
    # something external moved the arm (a reset or a manual nudge); follow it
    # instead of dragging the arm back to a stale target.
    resync_deg: float = 20.0
    # (low, high) in the robot's action units; clamped targets keep the
    # integrator from winding up past a joint limit.
    joint_limits: dict[str, tuple[float, float]] | None = None

    # Per-joint (direction, ticks held); dropped when the key is released or
    # the direction flips, and cleared on every episode/pipeline reset.
    _hold: dict[str, tuple[float, int]] = field(default_factory=dict, init=False, repr=False)
    # The commanded joint target. It must persist between ticks: deriving it
    # from the measured angle each tick let gravity sag accumulate forever
    # (each tick accepted the tiny drop, so the arm visibly drooped or fell
    # back whenever it was left alone).
    _target: dict[str, float] = field(default_factory=dict, init=False, repr=False)

    def reset(self) -> None:
        self._hold.clear()
        self._target.clear()

    def _integrate(self, name: str, delta: float, base: float, peak: float) -> float:
        if delta == 0:
            self._hold.pop(name, None)
            return 0.0
        sign, ticks = self._hold.get(name, (0.0, 0))
        ticks = ticks + 1 if sign == delta else 1
        self._hold[name] = (delta, ticks)
        progress = min(ticks / max(1, self.ramp_ticks), 1.0)
        return delta * (base + (peak - base) * progress)

    def action(self, action: RobotAction) -> RobotAction:
        observation = self.transition.get(TransitionKey.OBSERVATION)
        if observation is None:
            raise ValueError("Joint keyboard teleoperation requires a robot observation")
        targets: dict[str, float] = {}
        for name in SO101_MOTOR_NAMES:
            current_key = f"{name}.pos"
            if current_key not in observation:
                raise ValueError(f"Joint keyboard teleoperation is missing {current_key}")
            delta = float(action.pop(f"{name}.delta", 0.0))
            current = float(observation[current_key])

            target = self._target.get(name)
            if target is None or abs(target - current) > self.resync_deg:
                target = current

            if name == "gripper":
                step = self._integrate(name, delta, self.gripper_step, self.gripper_step_max)
                target = min(100.0, max(0.0, target + step))
            else:
                target = target + self._integrate(
                    name, delta, self.joint_step_deg, self.joint_step_max_deg
                )
            if self.joint_limits and name in self.joint_limits:
                low, high = self.joint_limits[name]
                target = min(high, max(low, target))
            self._target[name] = target
            targets[current_key] = target
        return targets

    def transform_features(self, features):
        return features


def _scene_joint_limits(robot) -> dict[str, tuple[float, float]] | None:
    """Effective ``<motor>.pos`` bounds of a local SimRobot scene, if known.

    ``layout.json`` states the arm limits in sim joint space, while teleop
    targets are real-robot degrees; they differ by ``joint_offsets_deg``.
    """
    hub_path = getattr(getattr(getattr(robot, "config", None), "env", None), "hub_path", None)
    if not hub_path:
        return None
    try:
        scene_dir = Path(str(hub_path))
        if not scene_dir.is_dir():
            return None
        layout = json.loads((scene_dir / "layout.json").read_text())
        arm = layout.get("arm") or {}
        limits = arm.get("limits_deg") or {}
        offsets = list(arm.get("joint_offsets_deg") or [])
        out: dict[str, tuple[float, float]] = {"gripper": (0.0, 100.0)}
        for index, name in enumerate(SO101_MOTOR_NAMES):
            if name == "gripper":
                continue
            if name not in limits:
                return None
            low, high = limits[name]
            offset = float(offsets[index]) if index < len(offsets) else 0.0
            out[name] = (float(low) - offset, float(high) - offset)
        return out
    except Exception:
        return None


def build_keyboard_joint_pipeline(
    robot,
    *,
    joint_limits: dict[str, tuple[float, float]] | None = None,
) -> RobotProcessorPipeline[tuple[RobotAction, RobotObservation], RobotAction]:
    available = {name.removesuffix(".pos") for name in robot.action_features}
    if available != set(SO101_MOTOR_NAMES):
        raise ValueError(f"Keyboard joint teleoperation requires SO101 motors {SO101_MOTOR_NAMES}, got {sorted(available)}")
    if joint_limits is None:
        joint_limits = _scene_joint_limits(robot)
    return RobotProcessorPipeline[tuple[RobotAction, RobotObservation], RobotAction](
        steps=[KeyboardJointDeltaToTarget(joint_limits=joint_limits)],
        to_transition=robot_action_observation_to_transition,
        to_output=transition_to_robot_action,
    )