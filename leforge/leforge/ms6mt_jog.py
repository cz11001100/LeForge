"""Local Pallas manual inching. No PGIA, homing or automatic power.

An explicit confirmed power-on may switch Auto to Manual first, matching the
reference driver; AutoOn is observed only and never written or simulated.
"""
import asyncio
import logging
import math
import os
import secrets
import threading
import time

from anyio import from_thread
from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from .ms6mt_panel import Panel, Twin, _LOCAL, friendly, router
from lerobot.robots.ms6mt.robot import checked

STEPS = (.1, .2, .5)
SPEEDS = (1, 2, 3, 4, 5)
LIVE_LEASE = .30
LIVE_INTERVAL = .08
CONTINUOUS_MARGIN = 5.
LEASE = 3.0
HOLD_FRESH = .4
# Controller-side jogTimeout deadman and longest hold (10 min, as ARM).
HOLD_MAX = 600.
logger = logging.getLogger(__name__)


def enabled():
    return os.getenv("LEFORGE_MS6MT_JOG") == "1"


class Refused(ValueError):
    """Local validation failure before starting a command."""


class Manual:
    def __init__(self, panel):
        self.panel = panel
        self.robot = panel.robot
        if self.robot.mode != "read" or self.robot.jaw or self.robot.config.pgia:
            raise Refused("点动只允许使用独立的六轴连接。")
        self.c, self.r = self.robot.controller, self.robot.arm
        self.owned = self.attached = self.jog = False
        self.old_frame = self.distance = None
        self.stop_requested = threading.Event()
        self.hold_cancel = threading.Event()
        self.hold_until = 0.
        self.jog_mode = 1
        self.hold_reason = ""
        self.speed_override = None
        self.confirm_deadline = 0.
        self.pending = None
        self.message = ""
        self.last_step = 0.
        self.limits = []
        self.refresh_limits()

    def refresh_limits(self):
        limits = []
        for i in range(1, 7):
            low, high = sorted(self.r.get_limit(i, timeout=600))
            if not all(map(math.isfinite, (low, high))) or low >= high:
                raise RuntimeError(f"J{i} 限位无效")
            limits.append((max(low, -180.)+.2, min(high, 180.)-.2))
        self.limits = limits

    def status(self, *, inching=False):
        safety = list(self.c.get_status(timeout=600))
        mode = self.r.get_operate_mode(timeout=600)
        errors = self.c.check_error(timeout=600)
        jog = list(self.r.get_jog_mode(timeout=600))
        normal = self.r.get_mode(timeout=600) == 0
        pose = list(self.robot.positions().values())
        info = self.robot.info
        if len(safety) < 6 or len(jog) < 2 or len(pose) != 6 or not isinstance(errors, list):
            raise RuntimeError("设备状态不完整。")
        blocks = []
        if type(mode) is not int or mode not in (1, 2) or mode != safety[5]:
            blocks.append("机器人与控制柜模式不一致或不支持")
        if any(type(v) is not int or v not in (0, 1) for v in safety[:5]) or type(safety[5]) is not int:
            blocks.append("控制柜安全状态无效")
        if safety[0] != 0 or safety[1] != 0:
            blocks.append("急停或保护停信号有效")
        if safety[2] != 0:
            blocks.append("三段开关未处于中间档")
        if not normal or info["drag"] != 0 or info["recording"] != 0:
            blocks.append("非普通模式、拖动或轨迹记录中")
        if info["moving"] not in (0, 1):
            blocks.append("机械臂未静止")
        if inching and jog[:2] != [self.jog_mode, 1]:
            blocks.append("点动模式已改变")
        if not inching and jog[1] != 0:
            blocks.append("已有 Jog 会话")
        if errors:
            blocks.append("控制柜有报警")
        # Reference driver switches to Manual before power-on; AutoOn is a
        # physical signal read from the controller, not a local gate.
        on_blocks = blocks.copy()
        home_blocks = blocks.copy()
        if mode == 1:
            blocks.append("点动和下电须处于手动模式")
        if info["moving"] != 0:
            on_blocks.append("上电前须确认运动状态为停止")
        return dict(pose=pose, power=info["power"], home=info["home"], moving=info["moving"],
                    safety=safety, mode=mode, limits=self.limits, alarms=errors[:10],
                    blocks=blocks, on_blocks=on_blocks, home_blocks=home_blocks,
                    hold_supported=True, hold_protocol=3,
                    owned=self.owned, enabled=enabled(), sampled=time.time(),
                    message=self.message)

    def guard(self):
        if not enabled() or not self.owned or self.stop_requested.is_set():
            raise Refused("未取得本次操作授权，或已请求停止。")
        if self.c.get_login_count(timeout=500) not in (0, 1):
            raise RuntimeError("控制柜出现其他登录。")

    def acquire(self, phrase):
        if self.stop_requested.is_set() or not enabled() or self.owned or phrase != "MS6MT":
            raise Refused("服务未开放控制或确认信息有误。")
        if self.c.get_login_count(timeout=600) != 0:
            raise Refused("已有其他控制端登录。")
        checked(self.c.login(timeout=1200))
        self.owned = True
        self.guard()
        self.message = "已获取控制权，未改变供电或运动模式。"

    def release(self):
        self.pending = None
        try:
            self.end_jog()
        finally:
            if self.owned:
                checked(self.c.logout(timeout=1200))
                self.owned = False
        self.message = "已释放控制权，保持原供电状态。"

    def end_jog(self):
        # ExitStack runs every cleanup even if an earlier SDK operation fails.
        from contextlib import ExitStack
        with ExitStack() as clean:
            if self.attached:
                clean.callback(self._detach)
            if self.old_frame is not None:
                clean.callback(self._frame)
            if self.jog:
                clean.callback(self._disable)
                if self.distance is not None:
                    clean.callback(self._distance)
                checked(self.r.move_stop_jog(timeout=500))
                state = self.r.get_state(timeout=500)
                if state[2] not in (0, 1):
                    raise RuntimeError("未确认运动停止，请立即核对现场。")

    def _disable(self):
        checked(self.r.set_jog_mode(self.jog_mode, False, timeout=600))
        self.jog = False

    def _distance(self):
        checked(self.r.set_jog_distance(self.distance, timeout=600))
        self.distance = None

    def _frame(self):
        checked(self.r.set_frame_type(self.old_frame, timeout=600))
        self.old_frame = None

    def _detach(self):
        checked(self.r.detach(timeout=600))
        self.attached = False

    def verify(self, cmd, state):
        op = cmd["op"]
        if op == "off":
            if state["power"] != 1 or state["moving"] not in (0, 1) or state["blocks"]:
                raise Refused("仅在上电且停止运动后可申请下电。")
            return
        blockers = (state["on_blocks"] if op == "on"
                    else state["home_blocks"] if op == "home" else state["blocks"])
        if blockers:
            raise Refused("；".join(blockers))
        if op == "on":
            if state["power"] != 0 or state["moving"] != 0:
                raise Refused("当前状态不允许上电。")
            return
        if op == "home":
            if state["power"] != 1 or state["moving"] not in (0, 1):
                raise Refused("回零要求已上电且静止。")
            return
        if op not in ("step", "continuous") or state["power"] != 1 or state["home"] != 1:
            raise Refused("点动要求上电且已回零。")
        axis, speed = cmd.get("axis"), cmd.get("speed")
        if type(axis) is not int or not 1 <= axis <= 6 or type(speed) is not int or speed not in SPEEDS:
            raise Refused("关节或速度无效。")
        if op == "continuous":
            direction = cmd.get("direction")
            if (cmd.get("hold") is not True or "delta" in cmd or type(direction) is not int
                    or direction not in (-1, 1) or not isinstance(cmd.get("hold_id"), str)
                    or not 1 <= len(cmd["hold_id"]) <= 64):
                raise Refused("连续 Jog 必须指定方向和本次按压标识。")
            self.check_limits(state["pose"], axis, direction * CONTINUOUS_MARGIN)
        else:
            delta = cmd.get("delta")
            if cmd.get("hold", False) is not False or type(delta) not in (int, float) or abs(delta) not in STEPS:
                raise Refused("单步参数无效，请刷新 LeForge。")
            self.check_limits(state["pose"], axis, delta)

    def check_limits(self, pose, axis, delta):
        for i, (value, (lo, hi)) in enumerate(zip(pose, self.limits, strict=True), 1):
            target = value + (delta if axis == i else 0)
            if not lo <= value <= hi or not lo <= target <= hi:
                raise Refused(f"J{i} 超出限位：当前 {value:.3f}°，目标 {target:.3f}°，"
                              f"允许 {lo:.3f}° 至 {hi:.3f}°。")

    def check_hold(self):
        if self.stop_requested.is_set():
            raise Refused("已请求停止，未发送本步。")
        if self.hold_cancel.is_set():
            raise Refused(f"{self.hold_reason or '长按已释放'}，未发送本步。")
        if time.monotonic() >= self.hold_until:
            raise Refused("已达到最长按住时间，未发送本步。")

    def prepare(self, cmd):
        self.pending = None
        self.guard()
        state = self.status()
        self.verify(cmd, state)
        if cmd["op"] == "continuous":
            if not self.hold_until:
                self.hold_until = time.monotonic() + HOLD_MAX
            if self.speed_override is None:
                self.check_hold()
                self.speed_override = float(self.r.get_speed(timeout=500))
            if self.speed_override is None or not math.isfinite(self.speed_override) or not 0 < self.speed_override <= 100:
                raise Refused("控制柜速度倍率为零或无效，未发送本步。")
            self.check_hold()
        token = secrets.token_urlsafe(18)
        self.pending = (token, time.monotonic(), cmd.copy(), state["pose"], state["mode"])
        return {**cmd, "token": token, "pose":state["pose"]}

    def confirm(self, token, request_proof=None):
        pending, self.pending = self.pending, None
        if not pending or token != pending[0] or time.monotonic()-pending[1] > 8:
            raise Refused("确认已失效，请重新选择。")
        _, issued, cmd, origin, mode = pending
        self.confirm_deadline = min(issued + 8, time.monotonic() + 3)
        held = cmd["op"] == "continuous"
        if held:
            self.check_hold()
            if time.monotonic() - issued >= HOLD_FRESH:
                raise Refused("长按首次确认超过 400 毫秒，未发送本步。")
            if request_proof is None:
                raise Refused("缺少长按复核通道，未发送本步。")
            # First reply permits preparation only, never motion.
            self.confirm_deadline = min(self.confirm_deadline, self.hold_until)
        self.guard()
        if cmd["op"] in ("step", "continuous"):
            self.refresh_limits()
        state = self.status()
        self.verify(cmd, state)
        if mode != state["mode"]:
            raise Refused("操作模式已变化，请重新确认。")
        if max(abs(a-b) for a,b in zip(origin,state["pose"],strict=True)) > .03:
            raise Refused("位置已经变化，请重新确认。")
        if held:
            self.check_hold()
        if self.stop_requested.is_set():
            raise Refused("动作已取消。")
        if time.monotonic() >= self.confirm_deadline:
            raise Refused("准备阶段确认已过期，未发送动作。")
        if cmd["op"] in ("step", "continuous"):
            self.jog_once(cmd, state, request_proof)
            return
        if cmd["op"] == "home":
            try:
                # Robot commands need an attached robot; otherwise the
                # controller returns -560 ("Please attach the robot ID
                # correctly").  Attach for the home call and always detach.
                checked(self.r.attach(timeout=800))
                self.attached = True
                if state["mode"] == 1:
                    # Match the power-on path: home needs Manual, so switch once
                    # after the explicit confirm instead of leaving the button locked.
                    checked(self.r.set_operate_mode(2, timeout=600))
                    state = self.status()
                    if state["mode"] != 2:
                        raise Refused("未能切换到手动模式，禁止回零。")
                    self.verify(cmd, state)
                    if max(abs(a-b) for a,b in zip(origin,state["pose"],strict=True)) > .03:
                        raise Refused("切换模式后位置已变化，请重新确认。")
                checked(self.r.set_home(timeout=3000))
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    fresh = self.status()
                    if fresh["home"] == 1 and fresh["moving"] in (0, 1):
                        self.message = "已确认回零。"
                        return
                    time.sleep(.2)
                raise RuntimeError("回零结果未确认，请检查控制柜。")
            finally:
                self.end_jog()
        on = cmd["op"] == "on"
        switched = False
        if on and state["mode"] == 1:
            # The reference driver switches to Manual before power-on because
            # the controller rejects servo power in Auto mode (-5177).
            checked(self.r.set_operate_mode(2, timeout=600))
            state = self.status()
            self.verify(cmd, state)
            if state["mode"] != 2 or state["power"] != 0:
                raise Refused("未能切换到手动模式，禁止上电。")
            if max(abs(a-b) for a,b in zip(origin,state["pose"],strict=True)) > .03:
                raise Refused("切换模式后位置已变化，请重新确认。")
            switched = True
        checked(self.c.set_power_enable(on, robot_id=1, timeout=1200))
        deadline = time.monotonic()+5
        while time.monotonic()<deadline:
            if self.r.get_state(timeout=500)[0] == int(on):
                if not on:
                    self.message = "已确认下电。"
                else:
                    self.message = "已切换到手动模式并确认上电。" if switched else "已确认上电。"
                return
            time.sleep(.15)
        raise RuntimeError("供电结果未确认，禁止重复发送，请检查控制柜。")

    def run_continuous(self, cmd, fresh, request_proof):
        """One native MoveAlong per press. Only feedback and proofs follow it.
        jog_once owns the unconditional StopJog/restore/detach in finally.
        """
        axis, direction = cmd["axis"], cmd["direction"]
        index = axis - 1
        start = fresh["pose"]
        self.check_hold()
        # Renew the physical button proof after the potentially slow SDK preflight.
        nonce = secrets.token_urlsafe(18)
        issued = time.monotonic()
        deadline = min(self.confirm_deadline, issued + LIVE_LEASE, self.hold_until)
        if deadline <= issued or request_proof(cmd, nonce, deadline, fresh) != nonce:
            raise Refused("启动前按住状态未确认，未发送运动。")
        now = time.monotonic()
        budget = int((self.hold_until - now) * 1000)
        self.check_hold()
        if now >= deadline or budget < 50:
            raise Refused("连续 Jog 启动确认超时。")
        self.last_step = now
        checked(self.r.move_along(f"J{axis}", direction * cmd["speed"],
                                  timeout_ms=budget, timeout=150))
        self.message = "连续 Jog 已请求停止，请核对反馈。"
        end = min(self.hold_until, now + budget / 1000)
        lease = min(issued + LIVE_LEASE, end)
        previous, last_sample = start[index], now

        def running():
            if self.stop_requested.is_set() or self.hold_cancel.is_set():
                return False
            if time.monotonic() >= end:
                self.message = "连续 Jog 已达到最长按住时间，松开后才能再次启动。"
                return False
            if time.monotonic() >= lease:
                raise Refused("连续 Jog 按住状态超时，已请求停止。")
            return True

        while running():
            # Bound each read and recheck release between SDK calls.
            safety = list(self.c.get_status(timeout=80))
            if not running():
                break
            if (len(safety) < 6 or safety[:3] != [0,0,0] or safety[5] != 2
                    or safety[3:5] != fresh["safety"][3:5]):
                raise RuntimeError("连续 Jog 安全状态改变，已中止。")
            state = list(self.r.get_state(timeout=80))
            if not running():
                break
            if len(state) < 5 or state[:2] != [1,1] or state[2] not in (0,1,2) or state[3:5] != [0,0]:
                raise RuntimeError("连续 Jog 伺服或运动状态异常。")
            p = self.r.get_joint_pos(timeout=80)
            if not running():
                break
            pose = [float(getattr(p, f"j{i}")) for i in range(1,7)]
            if not all(map(math.isfinite, pose)) or any(
                    abs(a-b) > .04 for i,(a,b) in enumerate(zip(pose,start)) if i != index):
                raise RuntimeError("连续 Jog 反馈无效或其他轴发生偏移。")
            if time.monotonic() - now > .8 and abs(pose[index]-start[index]) < .01:
                raise Refused(f"J{axis} 连续 Jog 未检测到位移，已停止。控制柜倍率 {self.speed_override:g}%")
            if (pose[index]-start[index])*direction < -.04:
                raise RuntimeError("连续 Jog 运动方向异常。")
            t = time.monotonic()
            velocity = abs(pose[index]-previous) / max(.001, t-last_sample)
            previous, last_sample = pose[index], t
            self.check_limits(pose, axis, direction * max(CONTINUOUS_MARGIN, velocity * .5))
            if not running():
                break
            if self.c.check_error(timeout=80):
                raise RuntimeError("连续 Jog 检测到报警。")
            if not running():
                break
            if list(self.r.get_jog_mode(timeout=80))[:2] != [0,1]:
                raise RuntimeError("连续 Jog 模式已改变。")
            if not running():
                break
            sample = dict(fresh, pose=pose, moving=state[2], safety=safety, sampled=time.time(),
                          message=f"J{axis} 连续 Jog · 反馈 {pose[index]:.3f}°")
            nonce = secrets.token_urlsafe(18)
            sent = time.monotonic()
            reply = request_proof(cmd, nonce, lease, sample)
            if not running():
                break
            if reply != nonce:
                raise Refused("按住状态复核失败，已停止连续 Jog。")
            lease = min(sent + LIVE_LEASE, end)
            self.hold_cancel.wait(max(0., min(lease, t+LIVE_INTERVAL) - time.monotonic()))

    def jog_once(self, cmd, state, request_proof):
        held = cmd["op"] == "continuous"
        if not held and time.monotonic()-self.last_step < 1:
            raise Refused("请等待前一次点动结束。")
        axis, delta = cmd["axis"], cmd.get("delta")
        r = self.r
        try:
            checked(r.attach(timeout=800))
            self.attached = True
            # Real Pallas controllers can still report get_attached_id()==0
            # after a successful attach (see reference pallas_jog.py); trust
            # the attach return code instead.
            frame = r.get_frame_type(timeout=500)
            if held:
                self.check_hold()
            if frame not in (1,2,3,4,5):
                raise RuntimeError("未知坐标系。")
            if frame != 1:
                self.old_frame = frame
                checked(r.set_frame_type(1,timeout=500))
            self.jog_mode = 0 if held else 1
            self.jog = True
            checked(r.set_jog_mode(self.jog_mode, True, timeout=600))
            if not held:
                previous = r.get_jog_distance(timeout=500)
                if not math.isfinite(previous) or previous < 0:
                    raise RuntimeError("无法读取原寸动步长。")
                self.distance = previous
                checked(r.set_jog_distance(abs(delta), timeout=500))
                if not math.isclose(r.get_jog_distance(timeout=500), abs(delta), abs_tol=1e-6):
                    raise RuntimeError("寸动步长回读不一致。")
            if (r.get_frame_type(timeout=500) != 1 or
                    list(r.get_jog_mode(timeout=500))[:2] != [self.jog_mode, 1]):
                raise RuntimeError("轴坐标或 Jog 模式回读不一致。")
            if held:
                self.check_hold()
                issued = time.monotonic()
                if issued >= self.confirm_deadline:
                    raise Refused("控制柜点动准备超时，未发送本步。")
                # The one-shot proof is bound to this step. Setup, a ping or
                # a previous step's confirmation cannot renew the motion lease.
                challenge = secrets.token_urlsafe(18)
                self.confirm_deadline = min(issued + HOLD_FRESH, self.hold_until)
                proof = request_proof(cmd, challenge, self.confirm_deadline)
                self.check_hold()
                if time.monotonic() >= self.confirm_deadline or proof is None:
                    raise Refused("长按复核未及时返回，未发送本步。")
                if proof != challenge:
                    raise Refused("长按复核不匹配，未发送本步。")
            self.guard()
            fresh = self.status(inching=True)
            if fresh["blocks"]:
                raise RuntimeError("点动条件已改变：" + "；".join(fresh["blocks"]))
            if fresh["power"] != 1 or fresh["home"] != 1:
                raise RuntimeError("供电或回零状态异常。")
            start = fresh["pose"]
            if any(abs(a-b)>.03 for a,b in zip(start,state["pose"],strict=True)):
                raise RuntimeError("准备期间位置已变化。")
            self.verify(cmd, fresh)
            if held:
                self.check_hold()
            now = time.monotonic()
            if now >= self.confirm_deadline:
                if held:
                    raise Refused(f"J{axis} 长按复核及状态检查耗时 {(now-issued)*1000:.0f} 毫秒，"
                                  "超过 400 毫秒，未发送本步。")
                raise Refused(f"J{axis} 单步确认已过期，未发送本步。")
            if held:
                self.run_continuous(cmd, fresh, request_proof)
                return
            target = start[axis-1] + delta
            if self.stop_requested.is_set():
                raise Refused("点动已取消。")
            self.last_step = now
            checked(r.move_along(f"J{axis}", math.copysign(cmd["speed"], delta),
                                 timeout_ms=0, timeout=600))
            deadline = time.monotonic() + 5
            motion_states = set()
            while time.monotonic() < deadline:
                if self.stop_requested.is_set():
                    break
                current = list(self.robot.positions().values())
                motion_states.add(self.robot.info["moving"])
                if (not all(map(math.isfinite, current)) or self.robot.info["power"] != 1
                        or self.robot.info["home"] != 1):
                    raise RuntimeError("点动期间反馈或供电异常，已中止。")
                if abs(current[axis-1] - target) <= min(.03, abs(delta)*.3):
                    break
                self.stop_requested.wait(.02)
            elapsed_ms = round((time.monotonic() - self.last_step)*1000)
        finally:
            self.end_jog()
        actual = list(self.robot.positions().values())
        displacement = actual[axis-1] - start[axis-1]
        detail = (f"J{axis} 起点 {start[axis-1]:.3f}°，目标 {target:.3f}°，"
                  f"实测 {actual[axis-1]:.3f}°，位移 {displacement:+.3f}°，{elapsed_ms} ms")
        logger.info("MS6MT single %s speed=%s states=%s", detail, cmd["speed"], sorted(motion_states))
        if self.stop_requested.is_set():
            self.message = "已请求停止，核对现场和实际角度后再操作。"
            return
        others = [abs(a-b) for i,(a,b) in enumerate(zip(actual,start)) if i!=axis-1]
        if not all(map(math.isfinite, actual)):
            raise RuntimeError("位置反馈无效。")
        # Reference verify_step tolerates 0.5 deg; mechanical compliance and
        # gravity leave a small amount of drift on the other axes.
        if abs(actual[axis-1]-target) > .2 or any(v > .5 for v in others):
            raise RuntimeError(
                f"反馈与目标不符：J{axis} 目标 {target:.3f}°，实际 {actual[axis-1]:.3f}°，"
                f"其他轴最大偏差 {max(others, default=0.):.3f}°。"
                "已停止点动，本次连接已锁定，请核对现场。")
        if abs(actual[axis-1]-target) > .04:
            raise Refused("未到位，已停止。" + detail)
        self.message = detail


async def _commands(ws, arm, twin=None):
    inbox = asyncio.Queue(maxsize=1)
    closed = asyncio.Event()
    busy = False
    last_seen = time.monotonic()
    proof_reply = None

    def resolve_proof(value=None):
        if proof_reply is not None and not proof_reply.done():
            proof_reply.set_result(value)

    async def ask_browser(cmd, nonce, deadline, sample=None):
        nonlocal proof_reply
        arm.check_hold()
        proof_reply = asyncio.get_running_loop().create_future()
        try:
            check = {k: cmd[k] for k in ("hold_id", "axis", "direction", "speed")}
            check["nonce"] = nonce
            if sample is not None:
                check["live"] = True
                if twin is not None:
                    sample["bodies"] = twin.project([*sample["pose"], None])
                    check["sample"] = sample
            await asyncio.wait_for(ws.send_json({"hold_check": check}), deadline - time.monotonic())
            return await asyncio.wait_for(proof_reply, deadline - time.monotonic())
        except asyncio.TimeoutError:
            return None
        finally:
            proof_reply = None

    def request_proof(cmd, nonce, deadline, sample=None):
        # Keep the SDK sequence on its worker. The socket reader remains
        # responsive to pointer release and disconnect throughout the wait.
        return from_thread.run(ask_browser, cmd, nonce, deadline, sample)

    async def receive():
        nonlocal last_seen
        try:
            while True:
                msg = await asyncio.wait_for(ws.receive_json(), LEASE)
                if not isinstance(msg, dict):
                    return
                last_seen = time.monotonic()
                op = msg.get("op")
                if op == "ping":
                    continue
                if op == "hold-end":
                    reasons = {"pointerup":"已松开按钮", "pointercancel":"指针操作取消",
                               "leave":"指针移出按钮", "capture":"失去指针捕获", "blur":"窗口失焦",
                               "stale":"状态更新超时", "proof":"长按复核失败"}
                    reason = str(msg.get("reason"))
                    arm.hold_reason = reasons.get(reason, "长按已释放")
                    elapsed = msg.get("elapsed")
                    arm.hold_cancel.set()
                    resolve_proof()
                    logger.info("MS6MT hold-end %s elapsed_ms=%s", arm.hold_reason,
                                elapsed if type(elapsed) is int else None)
                    continue
                if op == "hold-proof":
                    resolve_proof(msg.get("nonce"))
                    continue
                if op in ("stop", "close"):
                    arm.stop_requested.set()
                    return
                if busy or inbox.full():
                    return
                if op == "continuous":
                    if arm.hold_cancel.is_set():
                        arm.hold_until = 0.
                        arm.hold_reason = ""
                    arm.hold_cancel.clear()
                    arm.hold_until = time.monotonic() + HOLD_MAX
                    arm.speed_override = None
                inbox.put_nowait(msg)
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError):
            pass
        finally:
            closed.set()
            arm.stop_requested.set()
            arm.hold_cancel.set()
            resolve_proof()

    reader = asyncio.create_task(receive())
    awaiting_hold = False
    try:
        while not closed.is_set():
            # Do not put a full SDK poll and twin render between the challenge
            # and its reply. confirm() still rechecks every interlock.
            if not awaiting_hold:
                status = await run_in_threadpool(arm.status)
                if closed.is_set():
                    break
                if twin is not None:
                    status["bodies"] = twin.project([*status["pose"], None])
                await asyncio.wait_for(ws.send_json({"state":status}),1)
            awaiting_hold = False
            try:
                cmd = await asyncio.wait_for(inbox.get(), .06 if twin is not None and not arm.owned else .35)
            except asyncio.TimeoutError:
                continue
            if closed.is_set() or time.monotonic()-last_seen > LEASE:
                break
            busy = True
            reply = {"ack": True}
            try:
                op = cmd.get("op")
                if op == "claim":
                    await run_in_threadpool(arm.acquire,cmd.get("phrase"))
                elif op == "release":
                    await run_in_threadpool(arm.release)
                elif op in ("on","off","home","step","continuous"):
                    reply["confirm"] = await run_in_threadpool(arm.prepare,cmd)
                    awaiting_hold = op == "continuous"
                elif op == "confirm":
                    await run_in_threadpool(arm.confirm,cmd.get("token"),request_proof)
                elif op == "cancel":
                    arm.pending = None
                else:
                    raise Refused("不支持的请求。")
            except Refused as exc:
                logger.warning("MS6MT %s rejected: %s", op, exc)
                reply["warning"] = str(exc)
            finally:
                busy = False
            if not closed.is_set():
                await asyncio.wait_for(ws.send_json(reply),1)
    finally:
        arm.stop_requested.set()
        reader.cancel()
        await asyncio.gather(reader,return_exceptions=True)


@router.websocket("/ws/ms6mt-jog/{name}")
async def session(ws: WebSocket, name: str):
    from .utils.config import get_robot_record, is_valid_robot_name
    host = ws.headers.get("host","")
    if (not ws.client or ws.client.host not in _LOCAL or host.split(":")[0] not in _LOCAL
            or ws.headers.get("origin") != "http://"+host):
        await ws.close(code=1008)
        return
    await ws.accept()
    panel = Panel()
    arm = error = None
    try:
        record = get_robot_record(name) if is_valid_robot_name(name) else None
        if not record or record.get("model")!="ms6mt":
            raise Refused("请选择已保存的 MS6MT。")
        mode = await asyncio.wait_for(ws.receive_text(),5)
        if mode not in ("read", "read-twin"):
            raise Refused("请重新连接。")
        twin = await run_in_threadpool(Twin) if mode == "read-twin" else None
        await run_in_threadpool(panel.start,{"mode":"read"})
        arm = await run_in_threadpool(Manual,panel)
        await _commands(ws,arm,twin)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        error = friendly(exc)
    finally:
        try:
            try:
                if arm:
                    await run_in_threadpool(arm.release)
            finally:
                await run_in_threadpool(panel.close)
        except Exception as exc:
            error = "无法确认停止或释放，请立即核对控制柜。" + friendly(exc)
    try:
        await ws.send_json({"error":error} if error else {"closed":True})
        await ws.close()
    except (WebSocketDisconnect, RuntimeError):
        pass
