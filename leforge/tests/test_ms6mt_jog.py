"""Isolated Pallas doubles. Never construct a real controller in this suite."""
import asyncio
import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from leforge.ms6mt_jog import Manual, Refused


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
    r.get_operate_mode.return_value = 2
    r.get_jog_mode.return_value = [0,0]
    r.get_frame_type.return_value = 2
    r.get_limit.return_value = [170.,-170.]
    r.get_jog_distance.return_value = 1.
    r.get_attached_id.return_value = 1
    r.get_state.side_effect = lambda **kw: list(info.values())
    r.attach.return_value = r.detach.return_value = r.move_stop_jog.return_value = 0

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
        joints[axis.lower()+".pos"] += (1 if speed>0 else -1)*r.get_jog_distance.return_value
        return 0

    c.set_power_enable.side_effect=power
    r.set_frame_type.side_effect=frame
    r.set_jog_mode.side_effect=jog
    r.set_jog_distance.side_effect=distance
    r.move_along.side_effect=move
    return robot


class JogTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, LEFORGE_MS6MT_JOG="1"))
        self.robot=fake_robot()
        self.c,self.r=self.robot.controller,self.robot.arm
        self.j=Manual(SimpleNamespace(robot=self.robot))
        self.cmd=dict(op="step",axis=2,delta=-.1,speed=1)

    def test_twin_uses_status_sample_without_control(self):
        from leforge.ms6mt_jog import _commands, Twin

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
        self.r.set_operate_mode.assert_not_called()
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
        with patch("leforge.ms6mt_jog.time.monotonic",return_value=self.j.pending[1]+9):
            with self.assertRaises(Refused):
                self.j.confirm(t["token"])
        self.r.move_along.assert_not_called()

    def test_step(self):
        self.ready()
        t=self.j.prepare(self.cmd)
        self.r.move_along.assert_not_called()
        self.j.confirm(t["token"])
        self.r.move_along.assert_called_once_with("J2",-1.,timeout_ms=500,timeout=600)
        self.assertEqual(self.j.status()["pose"][1],-.1)
        self.assertEqual(self.r.get_frame_type(),2)
        self.assertEqual(self.r.get_jog_mode(),[1,0])
        self.assertEqual(self.r.get_jog_distance(),1.)
        self.r.move_stop_jog.assert_called_once()
        self.r.detach.assert_called_once()
        with self.assertRaises(Refused):
            self.j.confirm(t["token"])

    def test_stop_interrupts(self):
        self.ready()
        self.r.move_along.side_effect=lambda *args,**kw: self.j.stop_requested.set() or 0
        self.j.confirm(self.j.prepare(self.cmd)["token"])
        self.r.move_stop_jog.assert_called_once()
        self.r.detach.assert_called_once()

    def test_binding_mismatch(self):
        self.ready()
        self.r.get_attached_id.return_value=0
        with self.assertRaises(RuntimeError):
            self.j.confirm(self.j.prepare(self.cmd)["token"])
        self.r.move_along.assert_not_called()
        self.r.detach.assert_called_once()

    def test_fault_stop(self):
        self.ready()
        self.r.move_along.side_effect=TimeoutError("timeout")
        with self.assertRaises(TimeoutError):
            self.j.confirm(self.j.prepare(self.cmd)["token"])
        self.r.move_stop_jog.assert_called_once()
        self.r.detach.assert_called_once()
