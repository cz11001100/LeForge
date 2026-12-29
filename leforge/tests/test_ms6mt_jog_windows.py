"""Isolated Pallas doubles. Never construct a real controller in this suite."""
import asyncio
import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from leforge.ms6mt_jog_windows import Manual, Refused


def fake_robot():
    c, r = Mock(), Mock()
    info = dict(power=0, home=1, moving=0, drag=0, recording=0)
    joints = {f"j{k}.pos":0.0 for k in range(1,7)}
    robot = SimpleNamespace(mode="read", config=SimpleNamespace(pgia=False),
                            arm=r,controller=c,jaw=None,info=info,
                            positions=joints.copy,connect=Mock(),disconnect=Mock())
    c.get_login_count.return_value = 0
    c.get_status.return_value = [0,0,0,1,0,2]
    c.check_error.return_value = []
    c.login.return_value = c.logout.return_value = 0
    r.get_mode.return_value = 0
    r.get_speed.return_value = 10.
    r.get_operate_mode.return_value = 2
    r.get_jog_mode.return_value = [0,0]
    r.get_frame_type.return_value = 2
    r.get_limit.return_value = [170.,-170.]
    r.get_jog_distance.return_value = 1.
    r.get_attached_id.return_value = 1
    r.get_state.side_effect = lambda **kw: list(info.values())
    r.attach.return_value = r.detach.return_value = r.move_stop_jog.return_value = 0
    r.set_home.return_value = 0

    def power(on,**kw):
        info["power"]=int(on)
        return 0

    def frame(n,**kw):
        r.get_frame_type.return_value=n
        return 0

    def jog(mode,on,**kw):
        r.get_jog_mode.return_value=[mode,int(on)]
        return 0

    def distance(n,**kw):
        r.get_jog_distance.return_value=n
        return 0

    def move(axis,speed,**kw):
        if r.get_jog_mode.return_value == [0,1]:
            # Continuous mode has no target distance. Tests supply sampled positions.
            return 0
        joints[axis.lower()+".pos"] += (1 if speed>0 else -1)*r.get_jog_distance.return_value
        return 0

    c.set_power_enable.side_effect=power
    r.set_frame_type.side_effect=frame
    r.set_jog_mode.side_effect=jog
    r.set_jog_distance.side_effect=distance
    r.get_joint_pos.side_effect = lambda **kw: SimpleNamespace(**{f"j{i}": joints[f"j{i}.pos"] for i in range(1,7)})
    r.move_along.side_effect=move

    def operate_mode(mode,**kw):
        r.get_operate_mode.return_value=mode
        c.get_status.return_value[5]=mode
        return 0

    r.set_operate_mode.side_effect=operate_mode
    return robot


class JogTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, LEFORGE_MS6MT_JOG="1"))
        self.robot=fake_robot()
        self.c,self.r=self.robot.controller,self.robot.arm
        self.j=Manual(SimpleNamespace(robot=self.robot))
        self.cmd=dict(op="step",axis=2,delta=-.1,speed=1)
        self.hold = dict(op="continuous", hold=True, hold_id="press-1", axis=2, direction=-1, speed=1)

    @staticmethod
    def held_reply(cmd, nonce, deadline, sample=None):
        return nonce

    def test_twin_uses_status_sample_without_control(self):
        from leforge.ms6mt_jog_windows import _commands, Twin

        async def exercise():
            received = asyncio.Event()
            packets = []
            async def send(packet):
                packets.append(packet["state"])
                if len(packets) == 2:
                    received.set()
            async def receive():
                await received.wait()
                return {"op": "close"}
            values = iter((0., 40., 40.))
            self.robot.positions = lambda: dict(enumerate([next(values), 0., 0., 0., 0., 0.]))
            ws = SimpleNamespace(send_json=send, receive_json=receive)
            await asyncio.wait_for(_commands(ws, self.j, Twin()), 4)
            self.assertEqual([p["pose"][0] for p in packets], [0., 40.])
            self.assertNotEqual(packets[0]["bodies"], packets[1]["bodies"])
            self.assertEqual(len(packets[0]["bodies"]), 7)
        asyncio.run(exercise())
        self.c.login.assert_not_called()
        self.c.set_power_enable.assert_not_called()
        self.r.move_along.assert_not_called()

    def ready(self):
        self.j.acquire("MS6MT")
        self.robot.info["power"]=1

    def tearDown(self):
        self.j.release()
        self.c.com_open.assert_not_called()
        self.c.com_send.assert_not_called()
        self.r.move_j.assert_not_called()

    def test_locked(self):
        os.environ.pop("LEFORGE_MS6MT_JOG")
        self.assertFalse(self.j.status()["enabled"])
        with self.assertRaises(Refused):
            self.j.acquire("MS6MT")
        with self.assertRaises(Refused):
            self.j.prepare(dict(op="on"))
        self.c.login.assert_not_called()
        self.c.set_power_enable.assert_not_called()
        self.r.attach.assert_not_called()

    def test_busy(self):
        self.c.get_login_count.return_value=1
        with self.assertRaises(Refused):
            self.j.acquire("MS6MT")
        self.c.login.assert_not_called()

    def test_power_explicit(self):
        self.j.acquire("MS6MT")
        t=self.j.prepare(dict(op="on"))
        self.c.set_power_enable.assert_not_called()
        self.j.confirm(t["token"])
        self.assertEqual(self.robot.info["power"],1)
        with self.assertRaises(Refused):
            self.j.confirm(t["token"])
        self.j.confirm(self.j.prepare(dict(op="off"))["token"])
        self.assertEqual(self.robot.info["power"],0)
        self.assertEqual(self.c.set_power_enable.call_count,2)
        self.r.move_along.assert_not_called()

    def test_home_requires_power_and_is_confirmed(self):
        self.ready()
        self.robot.info["home"] = 0
        def home(**kw):
            self.robot.info["home"] = 1
            return 0
        self.r.set_home.side_effect = home
        token = self.j.prepare(dict(op="home"))["token"]
        self.r.set_home.assert_not_called()
        self.j.confirm(token)
        self.r.set_home.assert_called_once()
        self.assertEqual(self.robot.info["home"], 1)
        again = self.j.prepare(dict(op="home"))["token"]
        self.j.confirm(again)
        self.assertEqual(self.r.set_home.call_count, 2)
        self.assertEqual(self.robot.info["home"], 1)

    def test_home_requires_power(self):
        self.j.acquire("MS6MT")
        self.robot.info["home"] = 0
        with self.assertRaises(Refused):
            self.j.prepare(dict(op="home"))
        self.r.set_home.assert_not_called()

    def test_home_allows_ready_motion_state(self):
        self.ready()
        self.robot.info["home"] = 0
        self.robot.info["moving"] = 1
        def home(**kw):
            self.robot.info["home"] = 1
            return 0
        self.r.set_home.side_effect = home
        token = self.j.prepare(dict(op="home"))["token"]
        self.j.confirm(token)
        self.r.set_home.assert_called_once()
        self.assertEqual(self.robot.info["home"], 1)

    def test_home_attaches_and_detaches(self):
        self.ready()
        self.robot.info["home"] = 0
        attached = {"value": False}
        def attach(**kw):
            attached["value"] = True
            return 0
        def detach(**kw):
            attached["value"] = False
            return 0
        def home(**kw):
            if not attached["value"]:
                raise RuntimeError("[Error] -560 ")
            self.robot.info["home"] = 1
            return 0
        self.r.attach.side_effect = attach
        self.r.detach.side_effect = detach
        self.r.set_home.side_effect = home
        token = self.j.prepare(dict(op="home"))["token"]
        self.j.confirm(token)
        self.assertEqual(self.robot.info["home"], 1)
        self.assertFalse(attached["value"])
        self.r.attach.assert_called_once()
        self.r.detach.assert_called_once()

    def test_home_detaches_when_set_home_fails(self):
        self.ready()
        self.robot.info["home"] = 0
        self.r.set_home.side_effect = RuntimeError("[Error] -560 ")
        token = self.j.prepare(dict(op="home"))["token"]
        with self.assertRaises(RuntimeError):
            self.j.confirm(token)
        self.r.attach.assert_called_once()
        self.r.detach.assert_called_once()
        self.assertFalse(self.j.attached)

    def test_home_switches_auto_to_manual(self):
        self.auto_session()
        self.robot.info["power"] = 1
        self.robot.info["home"] = 0
        def home(**kw):
            self.robot.info["home"] = 1
            return 0
        self.r.set_home.side_effect = home
        token = self.j.prepare(dict(op="home"))["token"]
        self.r.set_operate_mode.assert_not_called()
        self.j.confirm(token)
        self.r.set_operate_mode.assert_called_once_with(2, timeout=600)
        self.r.set_home.assert_called_once()
        self.assertEqual(self.robot.info["home"], 1)

    def test_socket_home_command(self):
        from leforge.ms6mt_jog_windows import _commands
        self.ready()
        self.robot.info["home"] = 0
        def home(**kw):
            self.robot.info["home"] = 1
            return 0
        self.r.set_home.side_effect = home
        async def exercise():
            queue = asyncio.Queue()
            queue.put_nowait(dict(op="home"))
            async def send(packet):
                if "confirm" in packet:
                    queue.put_nowait(dict(op="confirm", token=packet["confirm"]["token"]))
                elif packet.get("ack") and self.r.set_home.called:
                    queue.put_nowait(dict(op="close"))
            ws = SimpleNamespace(send_json=send, receive_json=queue.get)
            await asyncio.wait_for(_commands(ws, self.j), 4)
        asyncio.run(exercise())
        self.r.set_home.assert_called_once()
        self.assertEqual(self.robot.info["home"], 1)

    def auto_session(self):
        self.r.get_operate_mode.return_value = 1
        self.c.get_status.return_value = [0, 0, 0, 1, 1, 1]
        self.j.acquire("MS6MT")

    def test_auto_power_switches_to_manual(self):
        self.auto_session()
        self.c.get_status.return_value[4] = 0  # AutoOn unconfirmed must not block
        token = self.j.prepare(dict(op="on"))["token"]
        self.c.set_power_enable.assert_not_called()
        self.r.set_operate_mode.assert_not_called()
        self.j.confirm(token)
        self.r.set_operate_mode.assert_called_once_with(2, timeout=600)
        self.assertEqual(self.r.get_operate_mode(), 2)
        self.assertEqual(self.robot.info["power"], 1)
        self.c.set_power_enable.assert_called_once_with(True, robot_id=1, timeout=1200)
        self.r.move_along.assert_not_called()

    def test_auto_blocks_jog_and_power_off(self):
        self.ready()
        self.r.get_operate_mode.return_value = 1
        self.c.get_status.return_value = [0, 0, 0, 1, 1, 1]
        for command in (self.cmd, dict(op="off")):
            with self.assertRaises(Refused):
                self.j.prepare(command)
        self.r.set_operate_mode.assert_not_called()

    def test_auto_power_aborts_when_manual_switch_fails(self):
        self.auto_session()
        self.r.set_operate_mode.side_effect = RuntimeError("controller refused")
        token = self.j.prepare(dict(op="on"))["token"]
        with self.assertRaises(RuntimeError):
            self.j.confirm(token)
        self.c.set_power_enable.assert_not_called()

    def test_auto_rechecks_safety(self):
        self.auto_session()
        for index, value in enumerate([1, 1, 1, -1, 0, 2]):
            if index == 4:
                continue  # AutoOn is informational; the panel switches to Manual
            with self.subTest(index=index):
                token = self.j.prepare(dict(op="on"))["token"]
                signals = self.c.get_status.return_value
                previous, signals[index] = signals[index], value
                with self.assertRaises(Refused):
                    self.j.confirm(token)
                signals[index] = previous
        token = self.j.prepare(dict(op="on"))["token"]
        self.r.get_operate_mode.return_value = 2
        self.c.get_status.return_value[5] = 2
        with self.assertRaises(Refused):
            self.j.confirm(token)
        self.c.set_power_enable.assert_not_called()

    def test_release_keeps_power(self):
        self.ready()
        self.j.release()
        self.c.logout.assert_called_once()
        self.c.set_power_enable.assert_not_called()

    def test_bad_inputs(self):
        self.ready()
        for bad in (dict(axis=7),dict(axis=True),dict(axis=0),dict(delta=1),
                    dict(speed=6),dict(speed=True),dict(delta=float("nan")),dict(op="open")):
            with self.assertRaises(Refused):
                self.j.prepare({**self.cmd,**bad})
        self.r.move_along.assert_not_called()

    def test_interlocks_on_confirmation(self):
        self.ready()
        for device,attr,bad in [(self.c,"get_status",[1,0,0,1,0,2]),
                                (self.c,"get_status",[0,1,0,1,0,2]),
                                (self.c,"get_status",[0,0,1,1,0,2]),
                                (self.c,"check_error",["alarm"]),
                                (self.r,"get_operate_mode",1),
                                (self.r,"get_limit",[-.25,20])]:
            self.j.refresh_limits()
            t=self.j.prepare(self.cmd)
            with patch.object(device,attr,return_value=bad):
                with self.assertRaises(Refused):
                    self.j.confirm(t["token"])
        self.r.move_along.assert_not_called()

    def test_lease(self):
        self.ready()
        t=self.j.prepare(self.cmd)
        with patch("leforge.ms6mt_jog_windows.time.monotonic",return_value=self.j.pending[1]+9):
            with self.assertRaises(Refused):
                self.j.confirm(t["token"])
        self.r.move_along.assert_not_called()

    def test_step(self):
        self.ready()
        t=self.j.prepare(self.cmd)
        self.r.move_along.assert_not_called()
        self.j.confirm(t["token"])
        self.r.move_along.assert_called_once_with("J2",-1.,timeout_ms=0,timeout=600)
        self.assertEqual(self.j.status()["pose"][1],-.1)
        self.assertEqual(self.r.get_frame_type(),2)
        self.assertEqual(self.r.get_jog_mode(),[1,0])
        self.assertEqual(self.r.get_jog_distance(),1.)
        self.r.move_stop_jog.assert_called_once()
        self.r.detach.assert_called_once()
        with self.assertRaises(Refused):
            self.j.confirm(t["token"])

    def test_continuous_single_start_many_proofs(self):
        self.ready()
        samples = []
        def sample(**kw):
            return SimpleNamespace(j1=.01*len(samples), j2=0., j3=0., j4=0., j5=0., j6=0.)
        self.r.get_joint_pos.side_effect = sample
        def reply(cmd, nonce, deadline, sample=None):
            if sample is not None:
                samples.append(sample)
            if len(samples)==5:
                self.j.hold_cancel.set()
            return nonce
        cmd = dict(self.hold, axis=1, direction=1, speed=5)
        self.j.confirm(self.j.prepare(cmd)["token"], reply)
        self.assertEqual(len(samples), 5)
        self.r.move_along.assert_called_once()
        self.assertEqual(self.r.move_along.call_args.args, ("J1", 5))
        self.assertTrue(5000 < self.r.move_along.call_args.kwargs["timeout_ms"] <= 600000)
        self.r.set_jog_mode.assert_any_call(0, True, timeout=600)
        self.r.set_jog_mode.assert_any_call(0, False, timeout=600)
        self.r.set_jog_distance.assert_not_called()
        self.r.get_jog_distance.assert_not_called()
        self.r.move_stop_jog.assert_called_once()
        self.r.set_speed.assert_not_called()

    def test_hold_cancel_before_confirm(self):
        self.ready()
        t = self.j.prepare(self.hold)
        self.j.hold_cancel.set()
        with self.assertRaises(Refused):
            self.j.confirm(t["token"])
        self.r.move_along.assert_not_called()

    def test_hold_expired(self):
        self.ready()
        t = self.j.prepare(self.hold)
        with patch("leforge.ms6mt_jog_windows.time.monotonic", return_value=self.j.pending[1]+.5):
            with self.assertRaises(Refused):
                self.j.confirm(t["token"])
        self.j.hold_until = 1
        with self.assertRaises(Refused):
            self.j.prepare(self.hold)
        self.r.move_along.assert_not_called()

    def test_hold_released_during_move(self):
        self.ready()
        self.r.move_along.side_effect=lambda *args,**kw: self.j.hold_cancel.set() or 0
        self.j.confirm(self.j.prepare(self.hold)["token"], self.held_reply)
        self.r.move_stop_jog.assert_called_once()
        self.r.detach.assert_called_once()
        self.assertFalse(self.j.stop_requested.is_set())

    def test_continuous_hard_cap(self):
        self.ready()
        with patch("leforge.ms6mt_jog_windows.HOLD_MAX", 20.), \
             patch("leforge.ms6mt_jog_windows.time.monotonic", return_value=10.) as clock:
            def reply(cmd, nonce, deadline, sample=None):
                if self.r.move_along.called:
                    clock.return_value += .1
                return nonce
            self.r.get_joint_pos.side_effect = lambda **kw: SimpleNamespace(
                j1=0., j2=10.-clock.return_value, j3=0., j4=0., j5=0., j6=0.)
            with patch.object(self.j.hold_cancel, "wait"):
                self.j.confirm(self.j.prepare(self.hold)["token"], reply)
            self.assertGreaterEqual(clock.return_value, 30.)
            self.r.move_along.assert_called_once_with("J2", -1, timeout_ms=20000, timeout=150)
            self.r.move_stop_jog.assert_called_once()

    def test_socket_release_during_continuous_feedback(self):
        from leforge.ms6mt_jog_windows import _commands
        self.ready()
        async def exercise():
            queue = asyncio.Queue()
            queue.put_nowait(self.hold)
            frames = []
            async def send(packet):
                self.assertNotIn("warning", packet)
                if "confirm" in packet:
                    queue.put_nowait(dict(op="confirm", token=packet["confirm"]["token"]))
                elif "hold_check" in packet:
                    check = packet["hold_check"]
                    if check.get("live"):
                        frames.append(check["sample"])
                    if len(frames) == 4:
                        queue.put_nowait(dict(op="hold-end", reason="pointerup"))
                    else:
                        queue.put_nowait(dict(op="hold-proof", nonce=check["nonce"]))
                elif packet.get("ack"):
                    self.r.move_stop_jog.assert_called_once()
                    queue.put_nowait(dict(op="close"))
            ws = SimpleNamespace(send_json=send, receive_json=queue.get)
            twin = SimpleNamespace(project=lambda pose: [pose] * 7)
            await asyncio.wait_for(_commands(ws, self.j, twin), 3)
            self.assertEqual(len(frames), 4)
            self.r.move_along.assert_called_once()
            self.r.set_jog_distance.assert_not_called()
        asyncio.run(exercise())

    def test_continuous_rejects_steps(self):
        self.ready()
        for cmd in (dict(self.hold,delta=.1), dict(self.hold,direction=0),
                    dict(self.hold,direction=True), dict(self.hold,hold=False)):
            with self.assertRaises(Refused):
                self.j.prepare(cmd)
        self.r.move_along.assert_not_called()

    def test_live_proof_loss_stops(self):
        self.ready()
        def lost(cmd, nonce, deadline, sample=None):
            return None if self.r.move_along.called else nonce
        with self.assertRaisesRegex(Refused, "复核失败"):
            self.j.confirm(self.j.prepare(self.hold)["token"], lost)
        self.r.move_along.assert_called_once()
        self.r.move_stop_jog.assert_called_once()
        self.r.detach.assert_called_once()

    def test_estop_during_continuous(self):
        self.ready()
        def trip(*a,**kw):
            self.c.get_status.return_value[0] = 1
            return 0
        self.r.move_along.side_effect=trip
        with self.assertRaisesRegex(RuntimeError, "安全状态"):
            self.j.confirm(self.j.prepare(self.hold)["token"], self.held_reply)
        self.r.move_stop_jog.assert_called_once()

    def test_hold_zero_speed_override(self):
        self.ready()
        self.r.get_speed.return_value = 0.
        with self.assertRaisesRegex(Refused, "速度倍率"):
            self.j.prepare(self.hold)
        self.r.move_along.assert_not_called()
        self.r.set_speed.assert_not_called()

    def test_hold_no_progress(self):
        self.ready()
        self.r.move_along.side_effect=lambda *args,**kw: 0
        with self.assertRaisesRegex(Refused, "未检测到位移.*倍率 10%"):
            self.j.confirm(self.j.prepare(self.hold)["token"], self.held_reply)
        self.r.move_stop_jog.assert_called_once()

    def test_slow_setup_requires_fresh_proof_and_rechecks_safety(self):
        self.ready()
        # Simulate a slow controller setup without sleeping or importing an SDK.
        with patch("leforge.ms6mt_jog_windows.time.monotonic", return_value=10.) as clock:
            def attach(**kwargs):
                clock.return_value += .48
                return 0
            self.r.attach.side_effect = attach
            self.r.move_along.side_effect=lambda *a, **kw: self.j.hold_cancel.set() or 0
            proof = Mock(side_effect=self.held_reply)
            self.j.confirm(self.j.prepare(self.hold)["token"], proof)
            self.assertEqual(proof.call_count, 2)
            self.j.hold_cancel.clear()
            self.r.move_along.assert_called_once()
            def estop(cmd, nonce, deadline):
                self.c.get_status.return_value[0] = 1
                return nonce
            with self.assertRaisesRegex(RuntimeError, "急停"):
                self.j.confirm(self.j.prepare(self.hold)["token"], estop)
            self.r.move_along.assert_called_once()
            self.assertEqual(self.r.detach.call_count, 2)

    def test_hold_rejects_old_client_and_missing_proof(self):
        self.ready()
        with self.assertRaisesRegex(Refused, "单步参数"):
            self.j.prepare(dict(self.cmd, hold=True))
        with self.assertRaisesRegex(Refused, "复核通道"):
            self.j.confirm(self.j.prepare(self.hold)["token"])
        self.r.attach.assert_not_called()
        self.r.move_along.assert_not_called()

    def test_hold_final_deadline_is_not_extended(self):
        self.ready()
        with patch("leforge.ms6mt_jog_windows.time.monotonic", return_value=10.) as clock:
            def slow_status(cmd, nonce, deadline):
                def read(**kwargs):
                    clock.return_value += .41
                    return [0,0,0,1,0,2]
                self.c.get_status.side_effect = read
                return nonce
            with self.assertRaisesRegex(Refused, "超过 400"):
                self.j.confirm(self.j.prepare(self.hold)["token"], slow_status)
        self.r.move_along.assert_not_called()
        self.r.detach.assert_called_once()

    def test_hold_final_limit_error_includes_axis_and_target(self):
        self.ready()
        self.r.get_limit.return_value = [-5.21, 20.]
        def drift(cmd, nonce, deadline):
            self.robot.positions = lambda: dict(enumerate([0., -.02, 0., 0., 0., 0.]))
            return nonce
        with self.assertRaisesRegex(Refused, "J2 超出限位.*-5.020"):
            self.j.confirm(self.j.prepare(self.hold)["token"], drift)
        self.r.move_along.assert_not_called()
        self.r.detach.assert_called_once()

    def test_hold_unanswered_or_cancelled_socket_challenge(self):
        from leforge.ms6mt_jog_windows import _commands
        async def exercise(case):
            arm = Manual(SimpleNamespace(robot=self.robot))
            arm.acquire("MS6MT")
            self.robot.info["power"] = 1
            queue = asyncio.Queue()
            queue.put_nowait(self.hold)
            checks = []
            async def send(packet):
                if "confirm" in packet:
                    queue.put_nowait(dict(op="confirm", token=packet["confirm"]["token"]))
                elif "hold_check" in packet:
                    check = packet["hold_check"]
                    checks.append(check)
                    self.assertEqual(check["hold_id"], self.hold["hold_id"])
                    self.r.move_along.assert_not_called()
                    if case == "wrong":
                        queue.put_nowait(dict(op="hold-proof", nonce="old-token"))
                    else:
                        queue.put_nowait(dict(op=case))
                elif packet.get("ack"):
                    self.assertIn("warning", packet)
                    queue.put_nowait(dict(op="close"))
            try:
                ws = SimpleNamespace(send_json=send, receive_json=queue.get)
                await asyncio.wait_for(_commands(ws, arm), 2)
                self.assertEqual(len(checks), 1)
                self.r.move_along.assert_not_called()
                self.assertFalse(arm.attached or arm.jog)
            finally:
                arm.release()
        for case in ("wrong", "ping", "hold-end", "close"):
            with self.subTest(case=case):
                asyncio.run(exercise(case))

    def test_hold_confirm_not_delayed_by_telemetry(self):
        from leforge.ms6mt_jog_windows import _commands
        self.ready()

        async def exercise():
            queue = asyncio.Queue()
            queue.put_nowait(self.hold)
            awaiting = False
            self.r.move_along.side_effect = lambda *a,**kw: self.j.hold_cancel.set() or 0
            async def send(packet):
                nonlocal awaiting
                if "state" in packet and awaiting:
                    await asyncio.sleep(.43)
                if "confirm" in packet:
                    awaiting = True
                    queue.put_nowait(dict(op="confirm", token=packet["confirm"]["token"]))
                elif "hold_check" in packet:
                    queue.put_nowait(dict(op="hold-proof", nonce=packet["hold_check"]["nonce"]))
                elif packet.get("ack"):
                    awaiting = False
                    self.assertNotIn("warning", packet)
                    queue.put_nowait({"op": "close"})
            ws = SimpleNamespace(send_json=send, receive_json=queue.get)
            await asyncio.wait_for(_commands(ws, self.j), 3)
            self.r.move_along.assert_called_once()
        asyncio.run(exercise())

    def test_hold_release_bypasses_busy_socket(self):
        from leforge.ms6mt_jog_windows import _commands
        self.ready()

        async def exercise():
            loop = asyncio.get_running_loop()
            queue = asyncio.Queue()
            queue.put_nowait(self.hold)
            def moving(*args, **kwargs):
                loop.call_soon_threadsafe(queue.put_nowait, {"op": "hold-end"})
                self.assertTrue(self.j.hold_cancel.wait(.3))
                return 0
            self.r.move_along.side_effect = moving
            async def send(packet):
                self.assertNotIn("warning", packet)
                if "confirm" in packet:
                    queue.put_nowait(dict(op="confirm", token=packet["confirm"]["token"]))
                elif "hold_check" in packet:
                    queue.put_nowait(dict(op="hold-proof", nonce=packet["hold_check"]["nonce"]))
                elif packet.get("ack"):
                    self.r.move_stop_jog.assert_called_once()
                    queue.put_nowait({"op": "close"})
            ws = SimpleNamespace(send_json=send, receive_json=queue.get)
            await asyncio.wait_for(_commands(ws, self.j), 3)
            self.r.move_along.assert_called_once()
        asyncio.run(exercise())

    def test_stop_interrupts(self):
        self.ready()
        self.r.move_along.side_effect=lambda *args,**kw: self.j.stop_requested.set() or 0
        self.j.confirm(self.j.prepare(self.cmd)["token"])
        self.r.move_stop_jog.assert_called_once()
        self.r.detach.assert_called_once()

    def test_attached_id_zero_still_jogs(self):
        self.ready()
        self.r.get_attached_id.return_value=0
        self.j.confirm(self.j.prepare(self.cmd)["token"])
        self.r.move_along.assert_called_once()

    def test_attach_failure_blocks_jog(self):
        self.ready()
        self.r.attach.return_value=-1
        with self.assertRaises(RuntimeError):
            self.j.confirm(self.j.prepare(self.cmd)["token"])
        self.r.move_along.assert_not_called()

    def test_fault_stop(self):
        self.ready()
        self.r.move_along.side_effect=TimeoutError("timeout")
        with self.assertRaises(TimeoutError):
            self.j.confirm(self.j.prepare(self.cmd)["token"])
        self.r.move_stop_jog.assert_called_once()
        self.r.detach.assert_called_once()
