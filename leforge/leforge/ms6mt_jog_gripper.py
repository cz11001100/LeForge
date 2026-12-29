"""PGIA on the existing MS6MT session; no second controller connection."""
import os

from lerobot.robots.ms6mt.pgia_grasp import PgiaGrasp
from lerobot.robots.ms6mt.pgia_protocol import PgiaError, PgiaSharedSession

from .ms6mt_jog import Refused


class JogGripper:
    def __init__(self, arm):
        self.arm = arm
        self.channel = None
        self.feedback = None
        self.fault = False

    @property
    def verified(self):
        return os.getenv("LEFORGE_MS6MT_PGIA_STOP_VERIFIED") == "1"

    def snapshot(self):
        return {"connected": self.channel is not None, "verified": self.verified,
                "position": None if self.feedback is None else self.feedback.position / 10.,
                "grip": None if self.feedback is None else self.feedback.grip,
                "fault": self.fault}

    def connect(self):
        self.arm.guard()
        if self.fault:
            raise Refused("夹爪通信异常，请检查现场并重新连接。")
        if self.channel is not None:
            raise Refused("夹爪已连接。")
        channel = PgiaSharedSession(self.arm.robot, port="com1", device=1)
        try:
            channel.open()
            self.feedback = channel.status()
            self.channel = channel
        except Exception as exc:
            try:
                channel.close()
            finally:
                raise Refused(f"夹爪读取失败：{exc}") from exc

    def close(self):
        channel, self.channel = self.channel, None
        self.feedback = None
        if channel is not None:
            channel.close()

    def interrupt(self):
        if self.channel is not None:
            self.channel.interrupt()

    def refresh(self):
        if self.channel is not None and not self.fault:
            try:
                self.feedback = self.channel.status()
            except Exception as exc:
                self.fault = True
                raise Refused(f"夹爪反馈异常：{exc}") from exc

    def step(self, direction):
        if type(direction) is not int or direction not in (-1, 1):
            raise Refused("夹爪方向无效。")
        self.arm.guard()
        if not self.verified:
            raise Refused("夹爪物理停止路径尚未验证，控制已锁定。")
        if self.channel is None or self.fault:
            raise Refused("夹爪未连接或已锁定。")
        state = self.arm.status()
        if state["blocks"] or state["power"] != 1 or state["home"] != 1:
            raise Refused("请确认机械臂已上电、回零且安全状态正常。")
        self.arm._check_ready_stationary(state, self.arm.stop_requested.is_set)
        current = self.channel.status()
        self.feedback = current
        if current.grip not in (1, 2):
            raise Refused("夹爪未确认静止。")
        target = current.position + 10 * direction
        if not 0 <= target <= 1000:
            raise Refused("夹爪已到行程边界。")
        def observe(value):
            self.feedback = value
            if self.arm.stop_requested.is_set():
                self.channel.interrupt()
                raise PgiaError("已请求停止，夹爪物理停止状态未知")
        worker = PgiaGrasp(self.channel, force_percent=20, speed_percent=10,
                           timeout_s=3., on_status=observe, position_tolerance=2)
        result = worker.move(target, require_object=False)
        if not result.success or not result.motion_stopped_confirmed:
            self.fault = True
            raise Refused(f"夹爪状态未确认：{result.reason}；请检查现场。")
