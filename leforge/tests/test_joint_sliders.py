"""Tests for the simulation page's joint-slider backend and mode switching."""

from __future__ import annotations

import json
import math

import pytest


def _obs(values: dict[str, float]) -> dict[str, float]:
    return {f"{name}.pos": value for name, value in values.items()}


class _Robot:
    def __init__(self, values: dict[str, float]) -> None:
        self.values = dict(values)

    def get_observation(self) -> dict[str, float]:
        return _obs(self.values)


def test_layout_joint_limits_subtracts_scene_offsets(tmp_path) -> None:
    from leforge.joint_sliders import layout_joint_limits

    layout = {
        "arm": {
            "limits_deg": {
                "shoulder_pan": [-100.0, 100.0],
                "shoulder_lift": [-90.0, 120.0],
                "elbow_flex": [-80.0, 80.0],
                "wrist_flex": [-70.0, 70.0],
                "wrist_roll": [-160.0, 160.0],
                "gripper": [-10.0, 100.0],
            },
            "joint_offsets_deg": [5.0, -10.0, 15.0, 0.0, 2.0, 0.0],
        }
    }
    (tmp_path / "layout.json").write_text(json.dumps(layout))

    limits = layout_joint_limits(tmp_path)

    assert limits is not None
    assert limits["shoulder_pan"] == (-105.0, 95.0)
    assert limits["shoulder_lift"] == (-80.0, 130.0)
    assert limits["elbow_flex"] == (-95.0, 65.0)
    assert limits["gripper"] == (0.0, 100.0)


def test_joint_control_payload_exposes_six_joints_and_home() -> None:
    from leforge.joint_sliders import joint_control_payload

    payload = joint_control_payload()

    names = [joint["name"] for joint in payload["joints"]]
    assert names == [
        "shoulder_pan",
        "shoulder_lift",
        "elbow_flex",
        "wrist_flex",
        "wrist_roll",
        "gripper",
    ]
    assert payload["joints"][-1]["unit"] == "percent"
    assert set(payload["home"]) == set(names)


def test_slider_teleop_initializes_from_observation_and_slews() -> None:
    from leforge.joint_sliders import JointSliderTeleop

    robot = _Robot(
        {
            "shoulder_pan": -4.0,
            "shoulder_lift": -100.0,
            "elbow_flex": 90.0,
            "wrist_flex": 70.0,
            "wrist_roll": 0.0,
            "gripper": 30.0,
        }
    )
    teleop = JointSliderTeleop(robot)
    teleop.connect()

    initial = teleop.get_action()
    assert teleop.is_connected is True
    assert initial["shoulder_pan.pos"] == pytest.approx(-4.0)
    assert initial["gripper.pos"] == pytest.approx(30.0)

    targets = teleop.set_targets({"shoulder_pan": 20.0, "gripper": 70.0})
    assert targets["shoulder_pan"] == pytest.approx(20.0)
    assert targets["gripper"] == pytest.approx(70.0)

    first = teleop.get_action()
    # 6 deg/tick max for arm joints, 5 units/tick for the gripper.
    assert first["shoulder_pan.pos"] == pytest.approx(2.0)
    assert first["gripper.pos"] == pytest.approx(35.0)
    assert first["shoulder_lift.pos"] == pytest.approx(-100.0)

    for _ in range(5):
        action = teleop.get_action()
    assert action["shoulder_pan.pos"] == pytest.approx(20.0)
    assert action["gripper.pos"] == pytest.approx(60.0)


def test_slider_teleop_clamps_targets_and_rejects_unknown_joints() -> None:
    from leforge.joint_sliders import JointSliderTeleop

    teleop = JointSliderTeleop(_Robot({}))
    teleop.connect()

    targets = teleop.set_targets({"shoulder_pan": 999.0, "gripper": -5.0})
    assert targets["shoulder_pan"] == pytest.approx(110.73, abs=0.01)
    assert targets["gripper"] == pytest.approx(0.0)

    with pytest.raises(ValueError, match="Unknown joint"):
        teleop.set_targets({"base_link": 1.0})
    with pytest.raises(ValueError, match="finite"):
        teleop.set_targets({"shoulder_pan": math.nan})
    with pytest.raises(ValueError, match="No joint targets"):
        teleop.set_targets({})


def test_slider_teleop_reset_follows_new_pose() -> None:
    from leforge.joint_sliders import JointSliderTeleop

    robot = _Robot({"shoulder_pan": 10.0, "gripper": 20.0})
    teleop = JointSliderTeleop(robot)
    teleop.connect()
    teleop.set_targets({"shoulder_pan": 80.0})

    robot.values = {"shoulder_pan": -5.0, "gripper": 36.0}
    teleop.reset()

    action = teleop.get_action()
    assert action["shoulder_pan.pos"] == pytest.approx(-5.0)
    assert action["gripper.pos"] == pytest.approx(36.0)


def test_set_joint_targets_requires_active_simulation_slider_session(monkeypatch) -> None:
    import leforge.teleoperate as teleop
    from leforge.joint_sliders import JointSliderTeleop

    monkeypatch.setattr(teleop, "teleoperation_active", False)
    assert teleop.handle_set_joint_targets(
        teleop.JointTargetsRequest(joints={"shoulder_pan": 1.0})
    )["success"] is False

    controller = JointSliderTeleop(_Robot({"shoulder_pan": 0.0}))
    controller.connect()
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_robot", object())
    monkeypatch.setattr(teleop, "current_backend", teleop.ROBOT_BACKEND_HARDWARE)
    assert "simulation" in teleop.handle_set_joint_targets(
        teleop.JointTargetsRequest(joints={"shoulder_pan": 1.0})
    )["message"].lower()

    monkeypatch.setattr(teleop, "current_backend", teleop.ROBOT_BACKEND_SIM)
    monkeypatch.setattr(teleop, "current_teleop_mode", "keyboard_joint")
    monkeypatch.setattr(teleop, "current_teleop", controller)
    assert "joint sliders" in teleop.handle_set_joint_targets(
        teleop.JointTargetsRequest(joints={"shoulder_pan": 1.0})
    )["message"].lower()

    monkeypatch.setattr(teleop, "current_teleop_mode", "joint_sliders")
    result = teleop.handle_set_joint_targets(
        teleop.JointTargetsRequest(joints={"shoulder_pan": 12.0})
    )
    assert result["success"] is True
    assert result["targets"]["shoulder_pan"] == pytest.approx(12.0)


def test_joint_sliders_rejected_for_hardware_and_recording() -> None:
    from leforge.keyboard_ee import normalize_teleop_mode
    from leforge.record import RecordingRequest, _validate_recording_request
    from leforge.teleoperate import TeleoperateRequest, _validate_teleoperation_request

    assert normalize_teleop_mode("joint_sliders") == "joint_sliders"

    sim_request = TeleoperateRequest(backend="sim", teleop_mode="joint_sliders")
    assert _validate_teleoperation_request(sim_request, "joint_sliders", "sim") is None

    hardware_request = TeleoperateRequest(
        leader_port="L",
        follower_port="F",
        leader_config="l",
        follower_config="f",
        backend="hardware",
        teleop_mode="joint_sliders",
    )
    assert "simulator" in (
        _validate_teleoperation_request(hardware_request, "joint_sliders", "hardware") or ""
    ).lower()

    recording = RecordingRequest(dataset_repo_id="a/b", single_task="t")
    assert "simulation page" in (
        _validate_recording_request(recording, "joint_sliders", "sim") or ""
    ).lower()


def test_set_teleop_mode_passes_leader_params_and_restarts(monkeypatch) -> None:
    import leforge.teleoperate as teleop

    last_request = teleop.TeleoperateRequest(backend="sim", teleop_mode="joint_sliders")
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_teleop_mode", "joint_sliders")
    monkeypatch.setattr(teleop, "_last_request", last_request)

    started: list[teleop.TeleoperateRequest] = []

    def fake_stop() -> dict:
        return {"success": True}

    def fake_start(request, websocket_manager=None) -> dict:
        started.append(request)
        return {"success": True}

    monkeypatch.setattr(teleop, "handle_stop_teleoperation", fake_stop)
    monkeypatch.setattr(teleop, "handle_start_teleoperation", fake_start)

    result = teleop.handle_set_teleop_mode(
        teleop.SetTeleopModeRequest(
            mode="leader", leader_port="/dev/ttyACM3", leader_config="00.json"
        )
    )

    assert result["success"] is True
    assert result["restarted"] is True
    assert started[0].teleop_mode == "leader"
    assert started[0].leader_port == "/dev/ttyACM3"
    assert started[0].leader_config == "00.json"
    assert teleop.current_teleop_mode == "leader"


def test_set_teleop_mode_restores_previous_session_when_new_input_fails(monkeypatch) -> None:
    import leforge.teleoperate as teleop

    last_request = teleop.TeleoperateRequest(backend="sim", teleop_mode="joint_sliders")
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_teleop_mode", "joint_sliders")
    monkeypatch.setattr(teleop, "_last_request", last_request)

    started: list[str] = []

    def fake_stop() -> dict:
        return {"success": True}

    def fake_start(request, websocket_manager=None) -> dict:
        started.append(request.teleop_mode)
        if request.teleop_mode == "leader":
            return {"success": False, "message": "Could not connect to the leader arm"}
        return {"success": True}

    monkeypatch.setattr(teleop, "handle_stop_teleoperation", fake_stop)
    monkeypatch.setattr(teleop, "handle_start_teleoperation", fake_start)

    result = teleop.handle_set_teleop_mode(
        teleop.SetTeleopModeRequest(
            mode="leader", leader_port="/dev/ttyNOPE", leader_config="00.json"
        )
    )

    assert result["success"] is False
    assert result["restored"] is True
    assert result["mode"] == "joint_sliders"
    assert "leader arm" in result["message"].lower()
    assert started == ["leader", "joint_sliders"]
    assert teleop.current_teleop_mode == "joint_sliders"


def test_set_teleop_mode_validates_before_stopping(monkeypatch) -> None:
    import leforge.teleoperate as teleop

    last_request = teleop.TeleoperateRequest(backend="sim", teleop_mode="joint_sliders")
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_teleop_mode", "joint_sliders")
    monkeypatch.setattr(teleop, "_last_request", last_request)
    stopped: list[bool] = []

    def fake_stop() -> dict:
        stopped.append(True)
        return {"success": True}

    monkeypatch.setattr(teleop, "handle_stop_teleoperation", fake_stop)
    monkeypatch.setattr(
        teleop,
        "handle_start_teleoperation",
        lambda request, websocket_manager=None: {"success": True},
    )

    result = teleop.handle_set_teleop_mode(
        teleop.SetTeleopModeRequest(mode="leader", leader_port="", leader_config="")
    )

    assert result["success"] is False
    assert "leader port" in result["message"].lower()
    assert stopped == []
    assert teleop.current_teleop_mode == "joint_sliders"
