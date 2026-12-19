# Copyright 2025 The HuggingFace Inc. team. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import queue

from leforge.keyboard_ee import SO101_MOTOR_NAMES
from leforge.keyboard_joint import KeyboardJointTeleop, build_keyboard_joint_pipeline


def _teleop_with_pressed(pressed: dict) -> KeyboardJointTeleop:
    # Bypass __init__ (no pynput listener needed) but supply the state the
    # inherited get_action path touches: the event queue it drains and the
    # press-recency order (later dict entries count as pressed later).
    teleop = object.__new__(KeyboardJointTeleop)
    teleop.event_queue = queue.Queue()
    teleop.current_pressed = pressed
    teleop._press_seq = len(pressed)
    teleop._press_order = {key: i + 1 for i, key in enumerate(pressed)}
    return teleop


def expected_state() -> dict[str, float]:
    return {f"{name}.pos": 10.0 for name in SO101_MOTOR_NAMES}


def test_keyboard_joint_keys_map_to_exactly_one_joint(monkeypatch) -> None:
    monkeypatch.setattr(KeyboardJointTeleop, "is_connected", property(lambda self: True))
    try:
        from pynput import keyboard
    except Exception:
        keyboard = None

    pressed = {"a": True, "d": True, "s": True, "w": True, "q": True, "e": True, "f": True, "r": True}
    if keyboard is not None:
        pressed.update({keyboard.Key.left: True, keyboard.Key.up: True})
    action = _teleop_with_pressed(pressed).get_action()

    expected = {
        "shoulder_pan.delta": -1.0 if keyboard is not None else 0.0,
        "shoulder_lift.delta": 1.0 if keyboard is not None else 0.0,
        "elbow_flex.delta": 1.0,
        "wrist_flex.delta": 1.0,
        "wrist_roll.delta": 1.0,
        "gripper.delta": 1.0,
    }
    assert action == expected
    assert len(action) == len(SO101_MOTOR_NAMES)


def test_keyboard_joint_pipeline_moves_only_commanded_joint() -> None:
    import pytest

    class _Robot:
        action_features = {f"{name}.pos": float for name in SO101_MOTOR_NAMES}

    pipeline = build_keyboard_joint_pipeline(_Robot())
    observation = expected_state()
    action = {f"{name}.delta": 0.0 for name in SO101_MOTOR_NAMES}
    action["elbow_flex.delta"] = 1.0
    action["gripper.delta"] = -1.0

    targets = pipeline((action, observation))

    # First tick of a hold is the fine step, not the full speed.
    assert targets["elbow_flex.pos"] == pytest.approx(10.48)
    assert targets["gripper.pos"] == pytest.approx(8.9)
    assert targets["shoulder_pan.pos"] == 10.0
    assert targets["shoulder_lift.pos"] == 10.0
    assert targets["wrist_flex.pos"] == 10.0
    assert targets["wrist_roll.pos"] == 10.0


def test_released_key_does_not_shadow_the_held_opposite(monkeypatch) -> None:
    """A once-used, already released direction key must not zero out the held
    one. The old get_action wrote 0 for released keys, so reversing out of a
    limit silently did nothing once both directions had been pressed."""
    try:
        from pynput import keyboard
    except Exception:
        return  # no graphical session: nothing to press

    monkeypatch.setattr(KeyboardJointTeleop, "is_connected", property(lambda self: True))

    # Right pressed, left released later in dict order.
    teleop = _teleop_with_pressed({keyboard.Key.right: True, keyboard.Key.left: False})
    assert teleop.get_action()["shoulder_pan.delta"] == 1.0

    teleop = _teleop_with_pressed({keyboard.Key.left: True, keyboard.Key.right: False})
    assert teleop.get_action()["shoulder_pan.delta"] == -1.0

    # Same for letters: a released 'a' must not kill a held 'd'.
    teleop = _teleop_with_pressed({"d": True, "a": False})
    assert teleop.get_action()["elbow_flex.delta"] == 1.0


def test_latest_pressed_direction_wins_while_both_held(monkeypatch) -> None:
    try:
        from pynput import keyboard
    except Exception:
        return

    monkeypatch.setattr(KeyboardJointTeleop, "is_connected", property(lambda self: True))

    teleop = _teleop_with_pressed({keyboard.Key.right: True, keyboard.Key.left: True})
    assert teleop.get_action()["shoulder_pan.delta"] == -1.0  # left pressed last

    teleop._press_order[keyboard.Key.right] = 99  # right pressed again
    assert teleop.get_action()["shoulder_pan.delta"] == 1.0


def test_idle_hold_does_not_follow_a_sagging_observation() -> None:
    """The commanded target must persist between ticks. Deriving it from the
    measured pose every tick let gravity sag accumulate (the arm visibly
    drooped / fell back when left alone)."""
    import pytest

    class _Robot:
        action_features = {f"{name}.pos": float for name in SO101_MOTOR_NAMES}

    pipeline = build_keyboard_joint_pipeline(_Robot())
    idle = {f"{name}.delta": 0.0 for name in SO101_MOTOR_NAMES}
    observation = expected_state()

    assert pipeline((idle, observation))["shoulder_lift.pos"] == pytest.approx(10.0)
    # Servo sags a little every tick; the held target must not chase it down.
    for sag in (9.6, 9.2, 8.8):
        observation = {**observation, "shoulder_lift.pos": sag}
        assert pipeline((idle, observation))["shoulder_lift.pos"] == pytest.approx(10.0)

    # A large external jump (reset / manual move) is followed instead.
    observation = {**observation, "shoulder_lift.pos": 40.0}
    assert pipeline((idle, observation))["shoulder_lift.pos"] == pytest.approx(40.0)


def test_target_stops_at_joint_limit_and_reverses_immediately() -> None:
    import pytest

    class _Robot:
        action_features = {f"{name}.pos": float for name in SO101_MOTOR_NAMES}

    pipeline = build_keyboard_joint_pipeline(
        _Robot(), joint_limits={"elbow_flex": (0.0, 11.0)}
    )
    observation = expected_state()
    hold = {f"{name}.delta": 0.0 for name in SO101_MOTOR_NAMES}
    hold["elbow_flex.delta"] = 1.0

    target = 0.0
    for _ in range(200):
        target = pipeline((hold, observation))["elbow_flex.pos"]
    assert target == pytest.approx(11.0)

    reverse = {f"{name}.delta": 0.0 for name in SO101_MOTOR_NAMES}
    reverse["elbow_flex.delta"] = -1.0
    assert pipeline((reverse, observation))["elbow_flex.pos"] < 11.0


def test_keyboard_joint_hold_ramps_then_release_restarts_slow() -> None:
    import pytest

    class _Robot:
        action_features = {f"{name}.pos": float for name in SO101_MOTOR_NAMES}

    pipeline = build_keyboard_joint_pipeline(_Robot())
    observation = expected_state()
    steps: list[float] = []
    current = observation["elbow_flex.pos"]
    for _ in range(25):
        action = {f"{name}.delta": 0.0 for name in SO101_MOTOR_NAMES}
        action["elbow_flex.delta"] = 1.0
        target = pipeline((action, observation))["elbow_flex.pos"]
        steps.append(target - current)
        current = target
        observation = {**observation, "elbow_flex.pos": current}

    assert steps[0] == pytest.approx(0.48)
    assert steps[-1] == pytest.approx(2.0)
    assert all(b >= a - 1e-9 for a, b in zip(steps, steps[1:]))
    assert steps[19] == pytest.approx(2.0)

    # Release one tick: hold state is dropped, target stays on the spot.
    idle = {f"{name}.delta": 0.0 for name in SO101_MOTOR_NAMES}
    assert pipeline((idle, observation))["elbow_flex.pos"] == pytest.approx(current)
    # Press again: back to the fine first step.
    action = {**idle, "elbow_flex.delta": 1.0}
    assert pipeline((action, observation))["elbow_flex.pos"] == pytest.approx(current + 0.48)

    # A pipeline reset (new episode) also restarts the ramp.
    for _ in range(5):
        pipeline((action, observation))
    pipeline.reset()
    assert pipeline((action, observation))["elbow_flex.pos"] == pytest.approx(current + 0.48)