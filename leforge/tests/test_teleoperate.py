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
"""Tests for leforge.teleoperate — request schema and status handlers."""

from __future__ import annotations

import pytest


def test_teleoperate_request_defaults_to_hardware_and_allows_sim() -> None:
    from leforge.teleoperate import TeleoperateRequest

    request = TeleoperateRequest()
    assert request.backend == "hardware"
    assert request.teleop_mode == "leader"

    sim_request = TeleoperateRequest(backend="sim", teleop_mode="keyboard_ee")
    assert sim_request.backend == "sim"
    assert sim_request.follower_port == ""

    from leforge.keyboard_ee import normalize_teleop_mode

    assert normalize_teleop_mode("keyboard_joint") == "keyboard_joint"


def test_handle_teleoperation_status_returns_dict() -> None:
    from leforge.teleoperate import handle_teleoperation_status

    result = handle_teleoperation_status()
    assert isinstance(result, dict)


def test_handle_get_joint_positions_returns_dict_when_idle() -> None:
    from leforge.teleoperate import handle_get_joint_positions

    result = handle_get_joint_positions()
    assert isinstance(result, dict)


def test_get_joint_positions_from_robot_uses_provided_object() -> None:
    from leforge.teleoperate import get_joint_positions_from_robot

    from tests.mocks import FakeRobot

    robot = FakeRobot()
    robot.connect()
    positions = get_joint_positions_from_robot(robot)
    assert isinstance(positions, dict)


def test_get_joint_positions_maps_degrees_to_radians_without_correction() -> None:
    """Every joint maps its Present_Position (degrees around the calibration
    center) straight to radians, deg * pi/180, with no per-joint offset.
    shoulder_lift/elbow_flex used to be run through a correction table; a
    calibration that would have triggered it is supplied here to prove the
    offset is gone and they now map like every other joint."""
    import math

    from leforge.teleoperate import get_joint_positions_from_robot

    class _Cal:
        # The removed correction derived its offset from range_min/range_max.
        range_min = 0
        range_max = 4095

    class _Robot:
        calibration = {"shoulder_lift": _Cal(), "elbow_flex": _Cal()}

        def get_observation(self):
            return {
                "shoulder_pan.pos": 0.0,
                "shoulder_lift.pos": 90.0,
                "elbow_flex.pos": -45.0,
                "wrist_flex.pos": 30.0,
                "wrist_roll.pos": 12.0,
                "gripper.pos": 50.0,
            }

    positions = get_joint_positions_from_robot(_Robot())

    assert positions["Rotation"] == pytest.approx(0.0)
    assert positions["Pitch"] == pytest.approx(math.radians(90.0))
    assert positions["Elbow"] == pytest.approx(math.radians(-45.0))
    assert positions["Wrist_Pitch"] == pytest.approx(math.radians(30.0))
    assert positions["Wrist_Roll"] == pytest.approx(math.radians(12.0))
    assert positions["Jaw"] == pytest.approx(math.radians(50.0))


def test_start_teleoperation_reports_connection_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A Robot that fails to connect must make the start handler return
    success=False and reset state so a retry isn't blocked."""
    import leforge.teleoperate as teleop

    monkeypatch.setattr(teleop, "teleoperation_active", False)
    monkeypatch.setattr(teleop, "setup_calibration_files", lambda leader, follower: ("leader", "follower"))

    class _Robot:
        cameras: dict = {}

        def connect(self) -> None:
            raise RuntimeError("serial port unavailable")

        def disconnect(self) -> None:
            pass

    monkeypatch.setattr(teleop, "create_robot", lambda **kwargs: _Robot())

    request = teleop.TeleoperateRequest(
        leader_port="COM_LEADER",
        follower_port="COM_FOLLOWER",
        leader_config="leader",
        follower_config="follower",
    )
    result = teleop.handle_start_teleoperation(request)

    assert result["success"] is False
    assert "follower" in result["message"].lower()
    assert "COM_FOLLOWER" in result["message"]
    assert teleop.teleoperation_active is False


def test_start_teleoperation_disconnects_follower_when_leader_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the follower connects but the leader fails, release the follower."""
    import leforge.teleoperate as teleop

    monkeypatch.setattr(teleop, "teleoperation_active", False)
    monkeypatch.setattr(teleop, "setup_calibration_files", lambda leader, follower: ("leader", "follower"))

    class _Follower:
        cameras = {"up": "observation.images.up"}

        def __init__(self) -> None:
            self.disconnected = False

        def connect(self) -> None:
            pass

        def disconnect(self) -> None:
            self.disconnected = True

    class _FailingBus:
        def connect(self) -> None:
            raise RuntimeError("leader offline")

    class _Leader:
        def __init__(self, config) -> None:
            self.bus = _FailingBus()
            self.disconnected = False

        def disconnect(self) -> None:
            self.disconnected = True

    follower = _Follower()
    monkeypatch.setattr(teleop, "create_robot", lambda **kwargs: follower)
    monkeypatch.setattr(teleop, "SO101Leader", _Leader)

    request = teleop.TeleoperateRequest(
        leader_port="COM_LEADER",
        follower_port="COM_FOLLOWER",
        leader_config="leader",
        follower_config="follower",
    )
    result = teleop.handle_start_teleoperation(request)

    assert result["success"] is False
    assert "leader" in result["message"].lower()
    assert follower.disconnected is True
    assert teleop.teleoperation_active is False


def test_reset_simulation_teleoperation_queues_worker_request(monkeypatch) -> None:
    import queue

    import leforge.teleoperate as teleop

    requests: queue.Queue = queue.Queue()
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_backend", teleop.ROBOT_BACKEND_SIM)
    monkeypatch.setattr(teleop, "current_robot", object())
    monkeypatch.setattr(teleop, "_reset_requests", requests)

    result = teleop.handle_reset_teleoperation(teleop.ResetTeleoperationRequest(seed=1000))

    assert result["success"] is True
    assert requests.get_nowait() == 1000


def test_start_simulation_keyboard_teleoperation_uses_robot_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keyboard EE can drive SimRobot without a serial bus or calibration."""
    import leforge.teleoperate as teleop

    monkeypatch.setattr(teleop, "teleoperation_active", False)
    monkeypatch.setattr(teleop, "current_backend", teleop.ROBOT_BACKEND_HARDWARE)

    class _Robot:
        action_features = {f"{name}.pos": float for name in (
            "shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"
        )}
        cameras = {
            "up": "observation.images.up",
            "side": "observation.images.side",
            "wrist": "observation.images.wrist",
        }

        def __init__(self) -> None:
            self.disconnected = False
            self.episode_ended = False
            self.resets: list[int | None] = []

        def connect(self) -> None:
            pass

        def start_episode(self, seed=None) -> None:
            self.resets.append(seed)
            self.episode_ended = False

        def get_observation(self) -> dict:
            return dict.fromkeys(self.action_features, 0.0)

        def send_action(self, action: dict) -> dict:
            return action

        def disconnect(self) -> None:
            self.disconnected = True

    class _Keyboard:
        is_connected = True

        def connect(self) -> None:
            pass

        def get_action(self) -> dict:
            return {"delta_x": 0.0, "delta_y": 0.0, "delta_z": 0.0, "gripper": 1.0}

        def disconnect(self) -> None:
            pass

    class _Pipeline:
        def __init__(self) -> None:
            self.resets = 0

        def __call__(self, pair):
            return pair[0]

        def reset(self) -> None:
            self.resets += 1

    robot = _Robot()
    pipeline = _Pipeline()
    created: dict = {}

    def _create_robot(**kwargs):
        created.update(kwargs)
        return robot

    monkeypatch.setattr(teleop, "create_robot", _create_robot)
    monkeypatch.setattr(teleop, "make_keyboard_ee_teleop", _Keyboard)
    monkeypatch.setattr(teleop, "build_keyboard_ee_pipeline", lambda robot: pipeline)

    request = teleop.TeleoperateRequest(backend="sim", teleop_mode="keyboard_ee")
    result = teleop.handle_start_teleoperation(request)

    assert result["success"] is True
    assert result["backend"] == "sim"
    assert result["cameras"] == ["up", "side", "wrist"]
    assert created["backend"] == "sim"
    assert created["sim_episode_length"] == 1_000_000
    assert teleop.handle_teleoperation_status()["backend"] == "sim"

    import time

    robot.episode_ended = True
    for _ in range(50):
        if robot.resets:
            break
        time.sleep(0.01)
    assert robot.resets == [None]
    assert pipeline.resets == 1

    assert teleop.handle_stop_teleoperation()["success"] is True
    assert robot.disconnected is True


def test_old_worker_cannot_clear_new_session_state(monkeypatch) -> None:
    import leforge.teleoperate as teleop

    monkeypatch.setattr(teleop, "_session_generation", 2)
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_robot", object())

    teleop._clear_session_state(1)

    assert teleop.teleoperation_active is True
    assert teleop.current_robot is not None
    teleop._clear_session_state(2)
    assert teleop.teleoperation_active is False
    assert teleop.current_robot is None


def test_stop_reports_timeout_without_forgetting_worker(monkeypatch) -> None:
    import leforge.teleoperate as teleop

    class _Worker:
        def is_alive(self):
            return True

        def join(self, timeout=None):
            pass

    worker = _Worker()
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "teleoperation_thread", worker)
    monkeypatch.setattr(teleop, "_session_generation", 3)

    result = teleop.handle_stop_teleoperation()

    assert result["success"] is False
    assert result["status_code"] == 409
    assert teleop.teleoperation_thread is worker


def test_start_simulation_leader_teleoperation_needs_no_follower_calibration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A physical leader can drive SimRobot with only leader calibration."""
    import leforge.teleoperate as teleop

    monkeypatch.setattr(teleop, "teleoperation_active", False)
    monkeypatch.setattr(teleop, "current_backend", teleop.ROBOT_BACKEND_HARDWARE)
    calibrated: list[str] = []
    monkeypatch.setattr(
        teleop,
        "setup_leader_calibration_file",
        lambda name: calibrated.append(name) or "leader",
    )

    class _Robot:
        action_features = {f"{name}.pos": float for name in (
            "shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"
        )}
        cameras = {"up": "observation.images.up"}

        def __init__(self) -> None:
            self.disconnected = False
            self.episode_ended = False
            self.resets: list[int | None] = []

        def connect(self) -> None:
            pass

        def start_episode(self, seed=None) -> None:
            self.resets.append(seed)
            self.episode_ended = False

        def get_observation(self) -> dict:
            return dict.fromkeys(self.action_features, 0.0)

        def send_action(self, action: dict) -> dict:
            return action

        def disconnect(self) -> None:
            self.disconnected = True

    class _Bus:
        def connect(self) -> None:
            pass

        def write_calibration(self, calibration) -> None:
            pass

    class _Leader:
        def __init__(self, config) -> None:
            self.bus = _Bus()
            self.calibration = {}

        def configure(self) -> None:
            pass

        def get_action(self) -> dict:
            return dict.fromkeys(_Robot.action_features, 0.0)

        def disconnect(self) -> None:
            pass

    robot = _Robot()
    monkeypatch.setattr(teleop, "create_robot", lambda **kwargs: robot)
    monkeypatch.setattr(teleop, "SO101Leader", _Leader)

    request = teleop.TeleoperateRequest(
        backend="sim",
        teleop_mode="leader",
        leader_port="COM_LEADER",
        leader_config="leader.json",
    )
    result = teleop.handle_start_teleoperation(request)

    assert result["success"] is True
    assert result["backend"] == "sim"
    assert calibrated == ["leader.json"]
    assert teleop.handle_stop_teleoperation()["success"] is True
    assert robot.disconnected is True


def test_reset_ball_queues_for_active_simulation(monkeypatch) -> None:
    import queue

    import leforge.teleoperate as teleop

    monkeypatch.setattr(teleop, "teleoperation_active", False)
    assert teleop.handle_reset_ball()["success"] is False

    requests: queue.Queue = queue.Queue()
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_robot", object())
    monkeypatch.setattr(teleop, "current_backend", teleop.ROBOT_BACKEND_SIM)
    monkeypatch.setattr(teleop, "_ball_reset_requests", requests)

    result = teleop.handle_reset_ball()
    assert result["success"] is True
    assert requests.get_nowait() is True


def test_reset_ball_rejects_hardware(monkeypatch) -> None:
    import leforge.teleoperate as teleop

    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_robot", object())
    monkeypatch.setattr(teleop, "current_backend", teleop.ROBOT_BACKEND_HARDWARE)
    result = teleop.handle_reset_ball()
    assert result["success"] is False
    assert "simulation" in result["message"].lower()


def test_release_keys_queues_for_active_session(monkeypatch) -> None:
    import queue

    import leforge.teleoperate as teleop

    monkeypatch.setattr(teleop, "teleoperation_active", False)
    monkeypatch.setattr(teleop, "current_teleop", None)
    assert teleop.handle_release_keys()["success"] is False

    requests: queue.Queue = queue.Queue()
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_teleop", object())
    monkeypatch.setattr(teleop, "_release_keys_requests", requests)

    assert teleop.handle_release_keys()["success"] is True
    assert requests.get_nowait() is True
