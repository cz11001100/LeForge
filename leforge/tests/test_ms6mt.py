"""Offline regression checks. The vendor object is replaced before any connect."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock

from leforge.ms6mt_panel import Panel, save_episode
from leforge.robot_factory import create_robot, create_robot_config, robot_cli_args
from lerobot.robots import make_robot_from_config
from lerobot.robots.ms6mt import MS6MTConfig
from lerobot.robots.ms6mt.robot import JOINTS, GAP
from lerobot.robots.ms6mt.pgia_protocol import read_request, write_request, parse_response, PgiaError


class MS6MTTests(unittest.TestCase):
    def setUp(self):
        self.sdk = Mock()
        self.ctrl = c = self.sdk.Controller.return_value
        self.arm = r = c.add_robot.return_value
        self.pos = SimpleNamespace(**{"j"+str(i): float(i) for i in range(1,7)})
        self.sdk.LocationJ.side_effect = lambda *a: a
        for obj, names in [(c, ("connect", "login", "set_data_unit", "disconnect", "logout")),
                           (r, ("attach", "detach", "abort"))]:
            for k in names:
                getattr(obj, k).return_value = 0
        r.get_joint_pos.return_value = self.pos
        r.get_axis_number.return_value = 6
        r.get_state.return_value = [1, 1, 0, 0, 0]
        c.get_status.return_value = [0, 0, 0, 1, 1, 1]
        r.get_mode.return_value = 0
        r.get_operate_mode.return_value = r.get_attached_id.return_value = 1
        r.get_speed.return_value = 2
        r.get_limit.return_value = [180., -180.]
        patcher = patch("lerobot.robots.ms6mt.robot.load_sdk",return_value=self.sdk)
        self.loading = patcher.start()
        self.addCleanup(patcher.stop)
        env = patch.dict(os.environ, LEFORGE_MS6MT_CONTROL="1")
        env.start()
        self.addCleanup(env.stop)

    def robot(self, mode="control"):
        r = create_robot(backend="ms6mt", ms6mt_mode=mode)
        self.addCleanup(r.disconnect)
        if mode=="control":
            r.confirm_control("MS6MT")
        r.connect()
        return r

    def test_factory(self):
        from lerobot.robots.so_follower import SO101FollowerConfig
        cfg = create_robot_config(backend="hardware",follower_port="COM5")
        self.assertIsInstance(cfg, SO101FollowerConfig)
        self.assertEqual(cfg.port, "COM5")
        self.assertIn("--robot.type=so101_follower",robot_cli_args(backend="hardware"))
        self.assertEqual(make_robot_from_config(MS6MTConfig()).name,"ms6mt")
        with self.assertRaises(ValueError):
            robot_cli_args(backend="ms6mt")

    def test_preview(self):
        with create_robot(backend="ms6mt",ms6mt_pgia=True) as r:
            self.assertEqual(tuple(r.get_observation()),JOINTS+(GAP,))
            for key in r.keys:
                obs=r.positions()
                obs[key]+=.5 if key!=GAP else 1.
                self.assertEqual(r.send_action(obs),obs)
                self.assertEqual(r.positions(),obs)
        self.loading.assert_not_called()

    def test_reject_old_schema(self):
        r=self.robot("preview")
        with self.assertRaises(ValueError):
            r.send_action(dict.fromkeys(["shoulder_pan.pos","shoulder_lift.pos","elbow_flex.pos",
                                        "wrist_flex.pos","wrist_roll.pos","gripper.pos"],0.))

    def test_invalid_values(self):
        r=self.robot("preview")
        for x in (float("nan"),float("inf"),True,"0",181, -89.4):
            with self.assertRaises(ValueError):
                r.send_action({**r.positions(),JOINTS[0]:x})
        with self.assertRaises(ValueError):
            r.send_action({**r.positions(),JOINTS[0]:-89.5,JOINTS[1]:-89.5})

    def test_read_only(self):
        r=self.robot("read")
        self.assertEqual(r.positions()["j6.pos"],6.)
        with self.assertRaises(PermissionError):
            r.send_action(r.positions())
        r.disconnect()
        self.sdk.Controller.assert_called_once_with(auto_init=False)
        self.ctrl.set_data_unit.assert_called_once_with(True)
        self.ctrl.disconnect.assert_called_once()
        for method in (self.ctrl.login,self.ctrl.set_power_enable,self.ctrl.com_open,
                       self.arm.attach,self.arm.abort,self.arm.move_j,self.arm.emi_end):
            method.assert_not_called()

    def test_linux_118_retries_same_session_without_login(self):
        error = RuntimeError("controller denied EMI write")
        error.code = -118
        self.ctrl.connect.side_effect = [error, 0]
        with patch("lerobot.robots.ms6mt.robot.sys.platform", "linux"), \
             patch("lerobot.robots.ms6mt.robot.time.sleep"):
            robot = self.robot("read")
            self.assertEqual(robot.positions()["j1.pos"], 1.)
        self.assertEqual(self.ctrl.connect.call_count, 2)
        self.sdk.Controller.assert_called_once_with(auto_init=False)
        self.ctrl.login.assert_not_called()
        self.arm.attach.assert_not_called()

    def test_windows_118_is_not_retried(self):
        error = RuntimeError("controller denied EMI write")
        error.code = -118
        self.ctrl.connect.side_effect = error
        with patch("lerobot.robots.ms6mt.robot.sys.platform", "win32"):
            with self.assertRaises(RuntimeError):
                self.robot("read")
        self.ctrl.connect.assert_called_once()

    def test_missing_confirm_or_env(self):
        r=create_robot(backend="ms6mt",ms6mt_mode="control")
        with self.assertRaises(PermissionError):
            r.connect()
        with patch.dict(os.environ,LEFORGE_MS6MT_CONTROL="0"),self.assertRaises(PermissionError):
            r.confirm_control("MS6MT")
        with self.assertRaises(ValueError):
            MS6MTConfig(mode="read",pgia=True)
        self.loading.assert_not_called()

    def test_wrong_device(self):
        self.arm.get_axis_number.return_value=5
        with self.assertRaises(RuntimeError):
            self.robot()
        self.arm.attach.assert_not_called()
        self.ctrl.destroy.assert_called_once()

    def test_move_one(self):
        def move(pos,timeout):
            self.pos.j6=pos[5]
            return 0
        self.arm.move_j.side_effect=move
        r=self.robot()
        goal={**r.positions(),"j6.pos":6.5}
        self.assertEqual(r.send_action(goal),goal)
        self.arm.move_j.assert_called_once_with((1.,2.,3.,4.,5.,6.5),timeout=3000)
        self.ctrl.set_power_enable.assert_not_called()
        self.arm.set_operate_mode.assert_not_called()

    def test_fault_latch(self):
        r=self.robot()
        self.arm.move_j.return_value=-4
        goal={**r.positions(),"j6.pos":6.5}
        with self.assertRaises(RuntimeError):
            r.send_action(goal)
        with self.assertRaises(RuntimeError):
            r.send_action(goal)
        self.arm.move_j.assert_called_once()
        self.arm.abort.assert_called_once()

    def test_preconditions(self):
        for method,bad in [(self.arm.get_state,[0,1,0,0,0]),(self.arm.get_state,[1,1,2,0,0]),
                           (self.ctrl.get_status,[1,0,0,1,1,1]),(self.ctrl.get_status,[0,1,0,1,1,1]),
                           (self.ctrl.get_status,[0,0,0,1,0,1]),(self.arm.get_speed,10),
                           (self.arm.get_mode,1),(self.arm.get_operate_mode,2),
                           (self.arm.get_limit,[6.,-6.])]:
            old=method.return_value
            method.return_value=bad
            with self.subTest(value=bad):
                r=self.robot()
                with self.assertRaises((ValueError,RuntimeError)):
                    r.send_action({**r.positions(),"j6.pos":6.5})
                r.disconnect()
            method.return_value=old
        self.arm.move_j.assert_not_called()

    def test_connect_timeout(self):
        self.ctrl.connect.side_effect=TimeoutError("-20039")
        p=Panel()
        result=p.handle(dict(op="start",mode="read"))
        self.assertIn("超时",result["error"])
        self.assertTrue(result["closed"])
        self.ctrl.disconnect.assert_called_once()
        self.ctrl.destroy.assert_called_once()

    def test_panel_step_replay(self):
        p=Panel()
        msg=p.handle(dict(op="start",mode="preview"))
        step=dict(op="step",token=msg["token"],index=2,delta=.1)
        self.assertAlmostEqual(p.handle(step)["pose"][2],-59.9)
        self.assertIn("error",p.handle(step))

    def monitor(self):
        self.ctrl.get_login_count.return_value = 0
        return create_robot(backend="ms6mt", ms6mt_mode="monitor", ms6mt_pgia=True, cameras={})

    def test_monitor_read_and_release(self):
        from lerobot.robots.ms6mt.pgia_protocol import crc16
        body = bytes.fromhex("01030600010001017b")
        self.ctrl.com_receive.return_value = (body + crc16(body).to_bytes(2, "little")).hex()
        r = self.monitor()
        r.connect()
        try:
            self.assertEqual(r.positions()[GAP], 37.9)
            with self.assertRaises(PermissionError):
                r.send_action({})
        finally:
            r.disconnect()
        self.ctrl.login.assert_called_once()
        self.arm.attach.assert_not_called()
        self.ctrl.set_power_enable.assert_not_called()
        self.arm.move_j.assert_not_called()
        for call in self.ctrl.com_send.call_args_list:
            self.assertEqual(call.args, ("com1", "0103020000030473"))
        self.assertEqual([m[0] for m in self.ctrl.method_calls][-4:],
                         ["com_close", "logout", "disconnect", "destroy"])

    def test_uninitialized_jaw_display_and_recovery(self):
        from lerobot.robots.ms6mt.pgia_protocol import crc16
        def reply(body):
            b = bytes.fromhex(body)
            return (b + crc16(b).to_bytes(2, "little")).hex()
        unavailable = reply("0103060000ffff03c1")
        ready = reply("0103060001000103e8")
        self.ctrl.com_receive.side_effect = [unavailable, unavailable, ready, unavailable, unavailable]
        r = self.monitor()
        r.connect()
        try:
            self.assertEqual(list(r.positions(display=True).values()), [1,2,3,4,5,6,None])
            self.assertIn("65535", r.info["jaw_warning"])
            self.assertEqual(r.positions(display=True)[GAP], 100.)
            self.assertNotIn("jaw_warning", r.info)
            self.assertIsNone(r.positions(display=True)[GAP])
            self.assertNotIn("grip", r.info)
            with self.assertRaises(PgiaError):
                r.get_observation()
        finally:
            r.disconnect()
        self.ctrl.logout.assert_called_once()
        for call in self.ctrl.com_send.call_args_list:
            self.assertEqual(call.args, ("com1", "0103020000030473"))

    def test_monitor_bad_feedback(self):
        r = self.monitor()
        self.ctrl.com_receive.return_value = "01030600010001017b0000"
        with self.assertRaises(PgiaError):
            r.connect()
        self.ctrl.com_close.assert_called_once()
        self.ctrl.logout.assert_called_once()
        self.ctrl.disconnect.assert_called_once()

    def test_monitor_busy(self):
        r = self.monitor()
        self.ctrl.get_login_count.return_value = 1
        with self.assertRaises(RuntimeError):
            r.connect()
        self.ctrl.login.assert_not_called()
        self.ctrl.com_open.assert_not_called()
        self.ctrl.logout.assert_not_called()

    def test_monitor_port_in_use(self):
        r = self.monitor()
        self.ctrl.com_open.side_effect = RuntimeError("-71")
        with self.assertRaises(RuntimeError):
            r.connect()
        self.ctrl.com_close.assert_not_called()
        self.ctrl.logout.assert_called_once()

    def test_pgia(self):
        cmd=write_request(1,0x0103,800)
        self.assertIsNone(parse_response(cmd,1,6,request=cmd))
        self.assertEqual(len(read_request(1,0x0200,3)),8)
        with self.assertRaises(PgiaError):
            parse_response(cmd[:-1]+bytes([cmd[-1]^1]),1,6,request=cmd)
        with self.assertRaises(ValueError):
            write_request(1,0x0103,1001)

    def test_invalid_samples(self):
        with self.assertRaises(ValueError):
            save_episode([(0,[0]*6,None),(2,[0]*6,None)],JOINTS,"read","test")


if __name__=="__main__":
    unittest.main()
