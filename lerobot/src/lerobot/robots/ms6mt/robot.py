"""MS6MT single-axis PTP adapter. Joint degrees, optional physical jaw gap in mm.

Read never logs in. Monitor logs in for COM1 only, without attaching. Explicit single-step control never
powers on, switches operating modes, homes, clears alarms or starts EMI.
"""
from __future__ import annotations

import importlib
import math
import os
import sys
import threading
import time
from contextlib import ExitStack
from numbers import Real
from pathlib import Path

from lerobot.cameras import make_cameras_from_configs
from ..robot import Robot
from . import MS6MTConfig
from .pgia_protocol import PgiaNotReady

JOINTS = tuple(f"j{i}.pos" for i in range(1, 7))
GAP = "pgia_mm.pos"
PREVIEW = (-90., -90., -60., -120., 90., 0.)
_SDK_LOCK = threading.Lock()


def load_sdk():
    """Only load the operator's local SDK, never install/fetch code."""
    location = os.environ.get("PALLAS_SDK_PYTHON")
    if not location:
        raise FileNotFoundError("Set PALLAS_SDK_PYTHON to the directory containing PallasSDK.")
    root = Path(location).resolve()
    pkg = root / "PallasSDK"
    lib = pkg / ("PallasSDK.dll" if sys.platform == "win32" else "libPallasSDK.so")
    if not (pkg / "__init__.py").is_file() or not lib.is_file():
        raise FileNotFoundError(f"未找到 {lib}。请将 PALLAS_SDK_PYTHON 指向含 PallasSDK 的目录。")
    with _SDK_LOCK:
        if "PallasSDK" in sys.modules:
            sdk = sys.modules["PallasSDK"]
            if Path(sdk.__file__).resolve().parent != pkg:
                raise RuntimeError("已有另一版本的 PallasSDK，请重启服务。")
            return sdk
        sys.path.insert(0, str(root))
        old = os.environ.get("PALLAS_SDK_LIB")
        os.environ["PALLAS_SDK_LIB"] = str(lib)
        try:
            return importlib.import_module("PallasSDK")
        finally:
            sys.path.remove(str(root))
            if old is None:
                os.environ.pop("PALLAS_SDK_LIB", None)
            else:
                os.environ["PALLAS_SDK_LIB"] = old


def _number(v):
    if isinstance(v, bool) or not isinstance(v, Real) or not math.isfinite(v):
        raise ValueError("只接受有限数值。")
    return float(v)


def checked(rc):
    if rc != 0:
        raise RuntimeError(f"Pallas SDK 返回 {rc!r}")


class MS6MT(Robot):
    config_class = MS6MTConfig
    name = "ms6mt"

    def __init__(self, config: MS6MTConfig):
        super().__init__(config)
        self.config = config
        self.mode = config.mode
        self.cameras = make_cameras_from_configs(config.cameras)
        self.keys = JOINTS + ((GAP,) if config.pgia else ())
        self.lock = threading.RLock()
        self.connected = False
        self.fault = False
        self._stack = ExitStack()
        self.controller = self.arm = self.jaw = None
        self.info = {}
        self._confirmed = False
        self._last = 0.

    @property
    def action_features(self):
        return dict.fromkeys(self.keys, float)

    @property
    def observation_features(self):
        return {**self.action_features,
                **{k: (cam.height, cam.width, 3) for k, cam in self.cameras.items()}}

    @property
    def is_connected(self):
        return self.connected and all(c.is_connected for c in self.cameras.values())

    @property
    def is_calibrated(self):
        return self.connected and (self.mode == "preview" or self.info.get("home") == 1)

    def calibrate(self):
        raise RuntimeError("MS6MT 零点和限位由控制柜管理，不使用 Feetech 标定。")

    def configure(self):
        pass

    def confirm_control(self, phrase):
        if self.connected or self.mode != "control" or phrase != "MS6MT":
            raise PermissionError("请在连接前确认机型。")
        if os.environ.get("LEFORGE_MS6MT_CONTROL") != "1":
            raise PermissionError("本次启动未允许真机单步。")
        self._confirmed = True

    def connect(self, calibrate=False):
        with self.lock:
            if self.connected:
                raise RuntimeError("已有连接。")
            if self.mode == "control" and not (self._confirmed and os.getenv("LEFORGE_MS6MT_CONTROL") == "1"):
                raise PermissionError("需要现场确认才能申请控制权。")
            self._confirmed = False
            self.fault = False
            self.info = {"mode": self.mode, "ip": self.config.ip, "axes": 6}
            self._preview = list(PREVIEW) + ([80.] if self.config.pgia else [])
            try:
                if self.mode != "preview":
                    self._open_session()
                self.connected = True
                if self.mode in ("monitor", "control") and self.config.pgia:
                    from .pgia_protocol import PgiaSharedSession
                    if self.mode == "monitor":
                        c = self.controller
                        if c.get_login_count(timeout=1000) != 0:
                            raise RuntimeError("控制柜已有登录，未申请控制权。")
                        checked(c.login(timeout=1200))
                        self._stack.callback(self._release_monitor)
                        if c.get_login_count(timeout=1000) not in (0, 1):
                            raise RuntimeError("检测到其他登录，停止读取。")
                    self.jaw = PgiaSharedSession(self, port="com1", device=1)
                    self.jaw.open()
                    self._stack.callback(self.jaw.close)
                if self.mode == "control" and self.config.pgia:
                    from .pgia_grasp import PgiaGrasp
                    self.jaw_step = PgiaGrasp(self.jaw, force_percent=20, speed_percent=10, timeout_s=3.)
                for camera in self.cameras.values():
                    camera.connect()
                    self._stack.callback(camera.disconnect)
                self.positions(display=self.mode == "monitor")
            except BaseException:
                self.disconnect()
                raise

    def _release_monitor(self):
        try:
            checked(self.controller.logout(timeout=1500))
        except Exception as exc:
            raise RuntimeError(f"无法确认控制权已释放，请核对控制柜。{exc}") from exc

    def _open_session(self):
        self._sdk = load_sdk()
        c = self.controller = self._sdk.Controller(auto_init=False)
        self._stack.callback(c.destroy)
        self.info["sdk"] = c.get_sdk_version()
        try:
            checked(c.connect(self.config.ip, self.config.port))
        except Exception:
            try:
                c.disconnect()
            except Exception:
                pass
            raise
        self._stack.callback(c.disconnect)
        self.info["firmware"] = c.get_controller_version(timeout=1200)
        checked(c.set_data_unit(True))  # SDK-local degrees / mm; never mix with ROS radian values.
        if self.mode == "control":
            checked(c.login(timeout=1200))
            self._stack.callback(c.logout)
        r = self.arm = c.add_robot(self.config.robot_id)
        n = r.get_axis_number(timeout=1000)
        if n != 6:
            raise RuntimeError(f"控制柜报告 {n} 轴，预期为六轴，已拒绝。")
        if self.mode == "control":
            checked(r.attach(timeout=1200))
            self._stack.callback(r.detach)
            if r.get_attached_id(timeout=600) != self.config.robot_id:
                raise RuntimeError("绑定机器人编号不匹配。")

    def disconnect(self):
        with self.lock:
            try:
                self._stack.close()
            finally:
                self.connected = self._confirmed = False
                self.arm = self.controller = self.jaw = None
                self.info = {}

    def positions(self, *, display=False):
        with self.lock:
            if not self.connected or self.fault:
                raise RuntimeError("连接已关闭或故障已锁定，请检查设备并重新连接。")
            if self.mode == "preview":
                return dict(zip(self.keys, self._preview, strict=True))
            try:
                r = self.arm
                state = r.get_state(timeout=600)
                if len(state) < 5:
                    raise RuntimeError("控制柜状态字段不全。")
                self.info.update(power=state[0], home=state[1], moving=state[2],
                                 drag=state[3], recording=state[4])
                p = r.get_joint_pos(timeout=600)
                values = [_number(getattr(p, f"j{i}")) for i in range(1, 7)]
                if self.jaw:
                    try:
                        status = self.jaw.status()
                    except PgiaNotReady as exc:
                        if not display or self.mode != "monitor":
                            raise
                        self.info.pop("grip", None)
                        self.info["jaw_warning"] = str(exc)
                        return dict(zip(self.keys, [*values, None], strict=True))
                    self.info.pop("jaw_warning", None)
                    self.info["grip"] = status.grip
                    values.append(status.position / 10.)
                return dict(zip(self.keys, values, strict=True))
            except Exception:
                self.fault = True
                raise

    def get_observation(self):
        return {**self.positions(), **{k: cam.async_read() for k, cam in self.cameras.items()}}

    def _check_ready(self):
        r = self.arm
        # Pallas V2.1.0_L / CPP_include/Controller.h, get_status.
        safety = list(self.controller.get_status(timeout=500))
        if len(safety) < 6 or safety[:2] != [0, 0] or safety[4:6] != [1, 1]:
            raise RuntimeError("控制柜急停、保护停、二次确认或操作模式未满足要求。")
        if (r.get_attached_id(timeout=500) != self.config.robot_id
                or r.get_operate_mode(timeout=500) != 1 or r.get_mode(timeout=500) != 0):
            raise RuntimeError("需要已绑定的自动 Move 状态。程序不会切换模式。")
        if list(r.get_state(timeout=500))[:5] != [1, 1, 0, 0, 0]:
            raise RuntimeError("请核对上电、回零、静止、拖动和轨迹记录状态。")
        if not 0 < _number(r.get_speed(timeout=500)) <= 5:
            raise RuntimeError("现场控制柜速度比例需大于 0 且不超过 5%。")
        if self.jaw and self.info.get("grip") not in (1, 2):
            raise RuntimeError("夹爪未就绪。")

    def _limits(self, goal):
        for axis, key in enumerate(JOINTS, 1):
            limits = sorted(_number(v) for v in self.arm.get_limit(axis, timeout=500))
            if len(limits) != 2 or not max(-180., limits[0]) + 0.2 <= goal[key] <= min(180., limits[1]) - 0.2:
                raise ValueError(f"J{axis} 超出控制柜与模型的共同限位，或距限位不足 0.2°。")

    def send_action(self, action):
        # Absolute keyed targets only. Never interpret an SO-101 action by array length.
        with self.lock:
            if self.mode in ("read", "monitor"):
                raise PermissionError("只读连接禁止动作。")
            if set(action) != set(self.keys):
                raise ValueError("需要完整的 MS6MT 动作字段，禁止混用 SO-101 数据。")
            goal = {k: _number(action[k]) for k in self.keys}
            current = self.positions()
            changed = [k for k in self.keys if abs(goal[k] - current[k]) > 1e-6]
            if not changed:
                return current
            if len(changed) != 1:
                raise ValueError("每次只能操作一个关节或夹爪。")
            k = changed[0]
            gap = k == GAP
            lo, hi, step = (0, 100, 1.) if gap else (-180, 180, .5)
            if abs(goal[k] - current[k]) < (.9 if gap else .09) or not lo <= goal[k] <= hi or abs(goal[k] - current[k]) > step + 1e-6:
                raise ValueError("单步超限，关节 ≤ 0.5°，夹爪 ≤ 1 mm。")
            if self.mode == "preview":
                if any(abs(goal[j]) > 180 for j in JOINTS) or not 0 <= goal.get(GAP, 0) <= 100:
                    raise ValueError("预览数值超出范围。")
                self._preview = [goal[j] for j in self.keys]
                return goal
            if self.mode != "control" or os.environ.get("LEFORGE_MS6MT_CONTROL") != "1":
                raise PermissionError("本次启动未允许真机单步。")
            if time.monotonic() - self._last < .5:
                raise ValueError("请等待上一步完成。")
            moving = False
            try:
                self._limits(goal)
                self._check_ready()
                fresh = self.positions()
                if any(abs(fresh[j] - current[j]) > 1e-6 for j in self.keys):
                    raise RuntimeError("动作前位置已变化，请重新确认。")
                if gap:
                    result = self.jaw_step.move(round(goal[GAP] * 10), require_object=False)
                    if not result.success:
                        raise RuntimeError(result.reason)
                else:
                    target = self._sdk.LocationJ(*(goal[j] for j in JOINTS))
                    moving = True
                    checked(self.arm.move_j(target, timeout=3000))
                    deadline = time.monotonic() + 4
                    stable = 0
                    while time.monotonic() < deadline:
                        time.sleep(.05)
                        sample = self.positions()
                        if self.info["moving"] == 0 and all(abs(sample[j] - goal[j]) < .04 for j in JOINTS):
                            stable += 1
                            if stable >= 3:
                                break
                        else:
                            stable = 0
                    else:
                        raise TimeoutError("未在限时内确认停止及到位，请检查真机。")
                    moving = False
                actual = self.positions()
                if self.info["moving"] != 0 or any(abs(actual[j] - goal[j]) > (.5 if j == GAP else .08)
                                                    for j in self.keys):
                    raise RuntimeError("未确认运动到位，已锁定本次连接。")
                return goal
            except Exception:
                self.fault = True
                if moving:
                    # Best effort only. No retries or automatic state resets.
                    self.arm.abort(timeout=500)
                raise
            finally:
                self._last = time.monotonic()
