"""Native Linux Jog tests using SDK doubles; no robot is connected."""
import os
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from leforge.ms6mt_jog import Refused
from leforge.ms6mt_jog_linux import LinuxManual
from tests.test_ms6mt_jog import fake_robot


@pytest.fixture
def arm():
    with patch.dict(os.environ, LEFORGE_MS6MT_JOG="1"):
        robot = fake_robot()
        jog = LinuxManual(SimpleNamespace(robot=robot))
        jog.acquire("MS6MT")
        robot.info["power"] = 1
        robot.arm.move_along.side_effect = None
        robot.arm.move_along.return_value = 0
        yield jog
        jog.release()


def test_hold_uses_native_continuous_and_restores_state(arm):
    r = arm.r
    assert arm.start_hold({"axis": 2, "direction": -1, "speed": 1},
                          threading.Event(), lambda: True) is None
    r.move_along.assert_called_once_with("J2", -1., timeout_ms=0, timeout=600)
    r.move_stop_jog.assert_not_called()
    arm.end_hold()
    r.move_stop_jog.assert_called_once()
    r.set_jog_mode.assert_any_call(0, True, timeout=600)
    r.set_jog_mode.assert_any_call(0, False, timeout=600)
    r.set_jog_distance.assert_not_called()
    r.detach.assert_called_once()
    assert r.get_frame_type() == 2


def test_tick_does_not_repeat_same_continuous_command(arm):
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1},
                          threading.Event(), lambda: True) is None
    state = arm.status()
    assert arm.tick_hold(state, threading.Event()) is None
    assert arm.tick_hold(state, threading.Event()) is None
    arm.r.move_along.assert_called_once_with("J1", 1., timeout_ms=0, timeout=600)
    arm.end_hold()


def test_target_tick_sends_slow_speed_once(arm):
    with patch("leforge.ms6mt_jog_linux.time.monotonic", side_effect=[0., 1., 1.5]):
        assert arm.start_hold({"axis": 1, "direction": 1, "speed": 10, "target": 10.},
                              threading.Event(), lambda: True) is None
        arm.r.move_along.assert_called_once_with("J1", 10., timeout_ms=0, timeout=600)
        arm.robot.positions = lambda: {f"j{i}.pos": 7.5 if i == 1 else 0. for i in range(1, 7)}
        assert arm.tick_hold(arm.status(), threading.Event()) is None
        assert arm.r.move_along.call_count == 2
        arm.r.move_along.assert_called_with("J1", .5, timeout_ms=0, timeout=600)
        assert arm.tick_hold(arm.status(), threading.Event()) is None
        assert arm.r.move_along.call_count == 2
    arm.end_hold()


@pytest.mark.parametrize("speed", [1, 6, 50, 100])
def test_linux_speed_range_reaches_sdk(arm, speed):
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": speed},
                          threading.Event(), lambda: True) is None
    arm.r.move_along.assert_called_once_with("J1", float(speed), timeout_ms=0, timeout=600)
    arm.end_hold()
    assert arm._step_parameters({"axis": 1, "direction": 1, "distance": .1, "speed": speed})[-1] == speed


@pytest.mark.parametrize("speed", [0, 101, -1, True, 2.5])
def test_linux_invalid_speed_never_moves(arm, speed):
    with pytest.raises(Refused):
        arm.start_hold({"axis": 1, "direction": 1, "speed": speed},
                       threading.Event(), lambda: True)
    with pytest.raises(Refused):
        arm._step_parameters({"axis": 1, "direction": 1, "distance": .1, "speed": speed})
    arm.r.move_along.assert_not_called()


def test_stop_or_expired_hold_prevents_start(arm):
    stopped = threading.Event()
    stopped.set()
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1}, stopped, lambda: True) == "stopped"
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1},
                          threading.Event(), lambda: False) == "stopped"
    assert arm.hold is None
    arm.r.move_along.assert_not_called()


def test_limit_and_step_are_rejected(arm):
    arm.robot.positions = lambda: {f"j{i}.pos": 166. if i == 1 else 0. for i in range(1, 7)}
    with pytest.raises(Refused):
        arm.start_hold({"axis": 1, "direction": 1, "speed": 1}, threading.Event(), lambda: True)
    with pytest.raises(Refused):
        arm.prepare({"op": "step", "axis": 1, "delta": .1, "speed": 1})
    arm.r.move_along.assert_not_called()


def test_motion_error_still_stops_and_restores(arm):
    arm.r.move_along.side_effect = TimeoutError("SDK timeout")
    with pytest.raises(TimeoutError):
        arm.start_hold({"axis": 1, "direction": 1, "speed": 1}, threading.Event(), lambda: True)
    arm.r.move_stop_jog.assert_called_once()
    arm.r.detach.assert_called_once()
    assert arm.r.get_frame_type() == 2


@pytest.mark.parametrize("attached_id", [2, -1])
def test_unconfirmed_binding_reports_id_without_motion(arm, attached_id):
    arm.r.get_attached_id.return_value = attached_id
    with pytest.raises(Refused, match=f"控制柜返回 {attached_id}"):
        arm.start_hold({"axis": 1, "direction": 1, "speed": 1}, threading.Event(), lambda: True)
    arm.r.move_along.assert_not_called()
    arm.r.set_jog_mode.assert_not_called()
    arm.r.detach.assert_called_once()


def test_attach_ack_with_zero_readback_matches_original_driver(arm):
    arm.r.get_attached_id.return_value = 0
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1},
                          threading.Event(), lambda: True) is None
    arm.r.attach.assert_called_once()
    arm.r.move_along.assert_called_once()
    arm.end_hold()
    arm.r.move_stop_jog.assert_called_once()
    arm.r.detach.assert_called_once()


def test_failed_attach_never_moves_and_attempts_cleanup(arm):
    arm.r.attach.side_effect = TimeoutError("attach reply lost")
    with pytest.raises(TimeoutError):
        arm.start_hold({"axis": 1, "direction": 1, "speed": 1}, threading.Event(), lambda: True)
    arm.r.move_along.assert_not_called()
    arm.r.detach.assert_called_once()


def test_websocket_release_stops_active_hold():
    import asyncio
    from leforge.ms6mt_jog_linux import commands

    async def run():
        entered = threading.Event()
        released = threading.Event()
        outgoing = asyncio.Queue()
        class Arm:
            owned = True
            stop_requested = threading.Event()
            def status(self):
                return {"pose": [0.] * 6}
            def start_hold(self, cmd, stopped, live):
                entered.set()
            def tick_hold(self, state, stopped=None):
                return None
            def end_hold(self, message="连续 Jog 已停止。"):
                released.set()
        async def receive():
            return await outgoing.get()
        async def send(_packet):
            pass
        ws = SimpleNamespace(receive_json=receive, send_json=send)
        task = asyncio.create_task(commands(ws, Arm()))
        await outgoing.put({"op": "hold_start", "id": "test", "axis": 1, "direction": 1, "speed": 1})
        assert await asyncio.to_thread(entered.wait, 2)
        await outgoing.put({"op": "hold_stop", "id": "test"})
        assert await asyncio.to_thread(released.wait, 2)
        await outgoing.put({"op": "close"})
        await asyncio.wait_for(task, 3)
    asyncio.run(run())


def test_websocket_watchdog_stops_hold_without_heartbeat():
    import asyncio
    from leforge.ms6mt_jog_linux import commands

    async def run():
        inbox = asyncio.Queue()
        packets = []
        calls = []
        class Arm:
            owned = True
            stop_requested = threading.Event()
            def status(self):
                return {"pose": [0.] * 6}
            def start_hold(self, cmd, stopped, live):
                calls.append("start")
                return None
            def tick_hold(self, state, stopped=None):
                return None
            def end_hold(self, message="连续 Jog 已停止。"):
                calls.append(("end", message))
        async def receive():
            return await inbox.get()
        async def send(packet):
            packets.append(packet)
        with patch("leforge.ms6mt_jog_linux.HOLD_LEASE", .15):
            task = asyncio.create_task(commands(SimpleNamespace(receive_json=receive, send_json=send), Arm()))
            await inbox.put({"op": "hold_start", "id": "h", "axis": 1, "direction": 1, "speed": 1})
            for _ in range(200):
                if any(isinstance(call, tuple) and call[0] == "end" for call in calls):
                    break
                await asyncio.sleep(.01)
            assert "start" in calls
            assert any(isinstance(call, tuple) and call[0] == "end" for call in calls)
            assert any("心跳超时" in str(packet.get("warning", "")) for packet in packets)
            await inbox.put({"op": "close"})
            await asyncio.wait_for(task, 3)
    asyncio.run(run())


def test_rapid_release_and_press_does_not_close_session():
    import asyncio
    from leforge.ms6mt_jog_linux import commands

    async def run():
        entered = threading.Event()
        allow_status = threading.Event()
        pulses = []
        inbox = asyncio.Queue()
        class Arm:
            owned = True
            stop_requested = threading.Event()
            def status(self):
                entered.set()
                allow_status.wait(2)
                return {"pose": [0.] * 6}
            def start_hold(self, cmd, stopped, live):
                pulses.append(cmd["id"])
            def tick_hold(self, state, stopped=None):
                return None
            def end_hold(self, message="连续 Jog 已停止。"):
                pass
        async def send(_packet):
            pass
        task = asyncio.create_task(commands(SimpleNamespace(receive_json=inbox.get, send_json=send), Arm()))
        assert await asyncio.to_thread(entered.wait, 2)
        await inbox.put({"op": "hold_start", "id": "first"})
        await inbox.put({"op": "hold_stop", "id": "first"})
        await inbox.put({"op": "hold_start", "id": "second"})
        await asyncio.sleep(.05)
        allow_status.set()
        for _ in range(40):
            if pulses:
                break
            await asyncio.sleep(.02)
        assert pulses and set(pulses) == {"second"}
        assert not task.done()
        await inbox.put({"op": "hold_stop", "id": "second"})
        await inbox.put({"op": "close"})
        await asyncio.wait_for(task, 3)
    asyncio.run(run())


@pytest.mark.parametrize("axis", ["X", "Y", "Z", "Yaw", "Pitch", "Roll"])
@pytest.mark.parametrize("frame", [2, 3, 5])
def test_cartesian_jog_direction_frame_and_restore(arm, axis, frame):
    assert arm.start_hold({"axis": axis, "frame": frame, "direction": -1, "speed": 1},
                          threading.Event(), lambda: True) is None
    arm.r.move_along.assert_called_once_with(axis, -1., timeout_ms=0, timeout=600)
    arm.end_hold()
    assert arm.r.get_frame_type() == 2
    arm.r.move_stop_jog.assert_called_once()
    arm.r.set_jog_distance.assert_not_called()
    if frame != 2:
        arm.r.set_frame_type.assert_any_call(frame, timeout=500)
        arm.r.set_frame_type.assert_any_call(2, timeout=600)


@pytest.mark.parametrize("axis,frame", [("J1", 1), ("X", 1), ("X", 4), ("x", 2),
                                        ("Roll", True), (1, 2), (1, 1.0), (True, 1)])
def test_invalid_axis_or_frame_rejected(arm, axis, frame):
    with pytest.raises(Refused):
        arm.start_hold({"axis": axis, "frame": frame, "direction": 1, "speed": 1},
                       threading.Event(), lambda: True)
    arm.r.move_along.assert_not_called()


def test_cartesian_frame_is_restored_on_motion_error(arm):
    arm.r.move_along.side_effect = TimeoutError("SDK timeout")
    with pytest.raises(TimeoutError):
        arm.start_hold({"axis": "Z", "frame": 3, "direction": 1, "speed": 1},
                       threading.Event(), lambda: True)
    arm.r.move_stop_jog.assert_called_once()
    arm.r.detach.assert_called_once()
    assert arm.r.get_frame_type() == 2


def test_ready_with_stable_feedback_can_jog_and_confirms_stop(arm):
    arm.robot.info["moving"] = 1
    assert arm.status()["blocks"] == []
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1},
                          threading.Event(), lambda: True) is None
    arm.r.move_along.assert_called_once()
    arm.end_hold()
    arm.r.move_stop_jog.assert_called_once()
    assert arm.r.get_jog_mode()[1] == 0


def test_hold_status_allows_moving_and_active_jog(arm):
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1},
                          threading.Event(), lambda: True) is None
    arm.robot.info["moving"] = 2
    assert arm.status()["blocks"] == []
    arm.robot.info["moving"] = 0
    arm.end_hold()


def test_tick_rejects_limit_margin_and_status_blocks(arm):
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1},
                          threading.Event(), lambda: True) is None
    arm.robot.positions = lambda: {f"j{i}.pos": 166. if i == 1 else 0. for i in range(1, 7)}
    with pytest.raises(Refused, match="限位"):
        arm.tick_hold(arm.status(), threading.Event())
    state = arm.status()
    state["blocks"] = ["控制柜有报警"]
    with pytest.raises(Refused, match="报警"):
        arm.tick_hold(state, threading.Event())
    arm.end_hold()
    arm.r.move_stop_jog.assert_called_once()


def test_ready_with_changing_feedback_never_moves(arm):
    arm.robot.info["moving"] = 1
    samples = iter([0., .1, .2, .3])
    arm.robot.positions = lambda: {f"j{i}.pos": next(samples) if i == 1 else 0. for i in range(1, 7)}
    with pytest.raises(Refused):
        arm.start_hold({"axis": 1, "direction": 1, "speed": 1}, threading.Event(), lambda: True)
    arm.r.move_along.assert_not_called()


def test_ready_becoming_moving_never_starts(arm):
    arm.robot.info["moving"] = 1
    initial = arm.status()
    def moving_feedback():
        arm.robot.info["moving"] = 2
        return {f"j{i}.pos": 0. for i in range(1, 7)}
    arm.robot.positions = moving_feedback
    with pytest.raises(Refused):
        arm._check_ready_stationary(initial)
    arm.r.move_along.assert_not_called()


def test_wait_stopped_rejects_active_jog_even_when_motion_state_zero(arm):
    arm.r.get_jog_mode.return_value = [0, 1]
    with patch("leforge.ms6mt_jog_linux.time.monotonic", side_effect=[0., 3.]):
        with pytest.raises(RuntimeError, match="未确认 Jog 停止"):
            arm._wait_stopped()
    arm.r.get_jog_mode.return_value = [0, 0]


def test_hold_waits_for_confirmed_stop(arm):
    arm.r.get_state.side_effect = [[1, 1, 1, 0, 0], [1, 1, 0, 0, 0]]
    with patch("leforge.ms6mt_jog_linux.time.sleep"):
        assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1},
                              threading.Event(), lambda: True) is None
        arm.end_hold()
    assert arm.r.get_state.call_count == 2


def test_controller_cartesian_feedback_is_read_only_and_frame_checked(arm):
    arm.r.get_cartesian_pos.return_value = SimpleNamespace(x=1, y=2, z=3, yaw=4, pitch=5, roll=6)
    sample = arm.cartesian()
    assert sample["values"] == [1., 2., 3., 4., 5., 6.]
    assert sample["frame"] == 2
    arm.r.set_frame_type.assert_not_called()
    arm.r.get_frame_type.side_effect = [2, 3]
    with pytest.raises(RuntimeError):
        arm.cartesian()


def test_native_step_requires_confirmation_and_restores_settings(arm):
    cmd = {"op": "native_step", "axis": 2, "direction": -1, "distance": .1, "speed": 1}
    pending = arm.prepare(cmd)
    arm.r.move_along.assert_not_called()
    with patch.object(arm.stop_requested, "wait", return_value=False):
        arm.confirm(pending["token"])
    arm.r.move_along.assert_called_once_with("J2", -1., timeout_ms=1000, timeout=600)
    assert arm.r.get_jog_distance() == 1.
    assert arm.r.get_frame_type() == 2
    arm.r.move_stop_jog.assert_called_once()
    arm.r.detach.assert_called_once()
    with pytest.raises(Refused):
        arm.confirm(pending["token"])


def test_native_step_cancelled_if_position_changed(arm):
    pending = arm.prepare({"op": "native_step", "axis": 1, "direction": 1, "distance": .1, "speed": 1})
    arm.robot.positions = lambda: {f"j{i}.pos": .1 if i == 1 else 0. for i in range(1, 7)}
    with pytest.raises(Refused):
        arm.confirm(pending["token"])
    arm.r.move_along.assert_not_called()


def test_target_stops_on_feedback_and_restores(arm):
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1, "target": 6.},
                          threading.Event(), lambda: True) is None
    arm.r.move_along.assert_called_once_with("J1", 1., timeout_ms=0, timeout=600)
    arm.robot.positions = lambda: {f"j{i}.pos": 5.99 if i == 1 else 0. for i in range(1, 7)}
    assert arm.tick_hold(arm.status(), threading.Event()) == "target"
    arm.end_hold("已接近目标，请核对实际角度。")
    assert arm.message == "已接近目标，请核对实际角度。"
    arm.r.move_stop_jog.assert_called_once()
    arm.r.detach.assert_called_once()


def test_target_slows_inside_slow_band(arm):
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 10, "target": 3.},
                          threading.Event(), lambda: True) is None
    arm.r.move_along.assert_called_once_with("J1", .5, timeout_ms=0, timeout=600)
    arm.end_hold()


def test_target_small_move_keeps_minimum_slow_speed(arm):
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1, "target": 1.},
                          threading.Event(), lambda: True) is None
    arm.r.move_along.assert_called_once_with("J1", .5, timeout_ms=0, timeout=600)
    arm.end_hold()


def test_target_rejects_wrong_direction_or_bad_limits(arm):
    for target, direction in [(1., -1), (float('nan'), 1), (170., 1)]:
        with pytest.raises(Refused):
            arm.start_hold({"axis": 1, "direction": direction, "speed": 1, "target": target},
                           threading.Event(), lambda: True)
    arm.r.move_along.assert_not_called()


def test_native_step_timeout_still_stops_and_restores(arm):
    pending = arm.prepare({"op": "native_step", "axis": "X", "frame": 3,
                           "direction": 1, "distance": .1, "speed": 1})
    arm.r.move_along.side_effect = TimeoutError("timed out")
    with pytest.raises(TimeoutError):
        arm.confirm(pending["token"])
    arm.r.move_stop_jog.assert_called_once()
    arm.r.detach.assert_called_once()
    assert arm.r.get_frame_type() == 2
    assert arm.r.get_jog_distance() == 1.


def test_target_stopped_event_ends_hold(arm):
    assert arm.start_hold({"axis": 1, "direction": 1, "speed": 1, "target": 1.},
                          threading.Event(), lambda: True) is None
    stopped = threading.Event()
    stopped.set()
    assert arm.tick_hold(arm.status(), stopped) == "stopped"
    arm.end_hold()
    arm.r.move_stop_jog.assert_called_once()
    arm.r.detach.assert_called_once()


def test_direct_power_acquires_control_and_checks_interlocks():
    with patch.dict(os.environ, LEFORGE_MS6MT_JOG="1"):
        robot = fake_robot()
        arm = LinuxManual(SimpleNamespace(robot=robot))
        arm.power_on_direct()
        robot.controller.login.assert_called_once()
        robot.controller.set_power_enable.assert_called_once_with(True, robot_id=1, timeout=1200)
        assert arm.owned and robot.info["power"] == 1
        arm.release()


def test_direct_power_denied_by_safety_and_releases_control():
    with patch.dict(os.environ, LEFORGE_MS6MT_JOG="1"):
        robot = fake_robot()
        robot.controller.get_status.return_value = [1, 0, 0, 1, 0, 2]
        arm = LinuxManual(SimpleNamespace(robot=robot))
        with pytest.raises(Refused):
            arm.power_on_direct()
        robot.controller.set_power_enable.assert_not_called()
        robot.controller.logout.assert_called_once()
        assert not arm.owned


def test_websocket_routes_direct_power_without_phrase():
    import asyncio
    from leforge.ms6mt_jog_linux import commands

    async def run():
        inbox = asyncio.Queue()
        packets = []
        class Arm:
            owned = False
            stop_requested = threading.Event()
            calls = 0
            def status(self):
                return {"pose": [0.] * 6}
            def power_on_direct(self):
                self.calls += 1
        arm = Arm()
        async def receive():
            return await inbox.get()
        async def send(packet):
            packets.append(packet)
            if packet.get("ack"):
                await inbox.put({"op": "close"})
        await inbox.put({"op": "power_on_direct"})
        await asyncio.wait_for(commands(SimpleNamespace(receive_json=receive, send_json=send), arm), 3)
        assert arm.calls == 1
        assert any(packet.get("ack") for packet in packets)
    asyncio.run(run())
