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

from leforge.keyboard_ee import KeyboardEEToTarget, LeForgeKeyboardEE, SO101_MOTOR_NAMES, build_keyboard_ee_pipeline


def test_keyboard_ee_target_swaps_gripper_endpoints_for_so101() -> None:
    step = KeyboardEEToTarget()
    close = step.action({"delta_z": 1.0, "gripper": 0.0})
    stay = step.action({"delta_z": 0.0, "gripper": 1.0})
    open_ = step.action({"delta_z": 0.0, "gripper": 2.0})

    assert close["gripper_vel"] == 2.0
    assert stay["gripper_vel"] == 1.0
    assert open_["gripper_vel"] == 0.0
    assert close["target_z"] == 1.0


def test_keyboard_ee_pipeline_uses_canonical_motor_order(monkeypatch) -> None:
    captured: dict = {}

    class _Kinematics:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class _Robot:
        action_features = {f"{name}.pos": float for name in reversed(SO101_MOTOR_NAMES)}

    monkeypatch.setattr("leforge.keyboard_ee.RobotKinematics", _Kinematics)

    build_keyboard_ee_pipeline(_Robot())

    assert captured["joint_names"] == list(SO101_MOTOR_NAMES)


def test_keyboard_ee_normalizes_invalid_released_gripper_value(monkeypatch) -> None:
    teleop = object.__new__(LeForgeKeyboardEE)
    monkeypatch.setattr(
        "lerobot.teleoperators.keyboard.KeyboardEndEffectorTeleop.get_action",
        lambda self: {"delta_x": 0.0, "delta_y": 0.0, "delta_z": 0.0, "gripper": -1},
    )

    action = LeForgeKeyboardEE.get_action(teleop)

    assert action["gripper"] == 1.0
