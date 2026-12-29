"""PGIA Jog integration tests with doubles; never connects to hardware."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from leforge.ms6mt_jog import Refused
from leforge.ms6mt_jog_gripper import JogGripper
from lerobot.robots.ms6mt.pgia_grasp import PgiaGrasp


@pytest.fixture
def setup_gripper():
    robot = object()
    arm = SimpleNamespace(robot=robot, guard=Mock(), stop_requested=Mock(),
                          status=Mock(return_value={"blocks": [], "power": 1, "home": 1}),
                          _check_ready_stationary=Mock())
    arm.stop_requested.is_set.return_value = False
    gripper = JogGripper(arm)
    channel = Mock()
    channel.status.return_value = SimpleNamespace(position=500, grip=1)
    with patch("leforge.ms6mt_jog_gripper.PgiaSharedSession", return_value=channel) as factory:
        gripper.connect()
        factory.assert_called_once_with(robot, port="com1", device=1)
        yield gripper, channel


def test_connection_is_read_only_and_reuses_arm_session(setup_gripper):
    gripper, channel = setup_gripper
    assert gripper.snapshot()["position"] == 50.
    channel.write.assert_not_called()
    gripper.close()
    channel.close.assert_called_once()


def test_unverified_stop_path_never_commands_jaw(setup_gripper):
    gripper, channel = setup_gripper
    with patch.dict("os.environ", {"LEFORGE_MS6MT_PGIA_STOP_VERIFIED": "0"}):
        with pytest.raises(Refused, match="停止路径"):
            gripper.step(1)
    channel.write.assert_not_called()


def test_step_is_bounded_and_checks_feedback(setup_gripper):
    gripper, channel = setup_gripper
    result = SimpleNamespace(success=True, motion_stopped_confirmed=True)
    with patch.dict("os.environ", {"LEFORGE_MS6MT_PGIA_STOP_VERIFIED": "1"}), \
         patch("leforge.ms6mt_jog_gripper.PgiaGrasp") as worker:
        worker.return_value.move.return_value = result
        gripper.step(-1)
        worker.return_value.move.assert_called_once_with(490, require_object=False)
        assert worker.call_args.kwargs["position_tolerance"] == 2
    channel.status.return_value = SimpleNamespace(position=0, grip=1)
    with patch.dict("os.environ", {"LEFORGE_MS6MT_PGIA_STOP_VERIFIED": "1"}):
        with pytest.raises(Refused, match="行程边界"):
            gripper.step(-1)


def test_ambiguous_jaw_result_latches_fault(setup_gripper):
    gripper, _ = setup_gripper
    with patch.dict("os.environ", {"LEFORGE_MS6MT_PGIA_STOP_VERIFIED": "1"}), \
         patch("leforge.ms6mt_jog_gripper.PgiaGrasp") as worker:
        worker.return_value.move.return_value = SimpleNamespace(success=False, motion_stopped_confirmed=False, reason="timeout")
        with pytest.raises(Refused, match="状态未确认"):
            gripper.step(1)
    assert gripper.fault


def test_one_mm_goal_cannot_succeed_at_unchanged_position():
    t = [0.]
    channel = Mock()
    channel.status.return_value = SimpleNamespace(initialized=1, grip=1, position=500)
    def sleep(seconds):
        t[0] += seconds
    worker = PgiaGrasp(channel, timeout_s=.5, poll_s=.1, clock=lambda: t[0],
                       sleep=sleep, position_tolerance=2)
    result = worker.move(510, require_object=False)
    assert not result.success
    assert worker.fault
