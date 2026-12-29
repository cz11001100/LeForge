"""Linux native joint and Cartesian Jog, adapted from AnyGrasp's native Jog path.

A continuous hold keeps the controller Jog running with timeout_ms=0 while the
hold heartbeat lease is renewed. Losing the heartbeat (or closing the session)
stops the jog through the same watchdog path. No ROS driver or second SDK
connection is started; the existing exclusive panel owns the controller.
"""
import asyncio
import logging
import math
import secrets
import threading
import time
from contextlib import ExitStack

from fastapi import WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from .ms6mt_jog import LEASE, Manual, Refused
from .ms6mt_panel import friendly
from .ms6mt_payload import PayloadState, handle_payload_op
from lerobot.robots.ms6mt.robot import checked

HOLD_LEASE = 0.8
SLOW_BAND_DEG = 4.0
SLOW_FACTOR = 0.05
MIN_SLOW_SPEED = 0.5
STOP_LEAD_S = 0.12
# Allow space to stop before approaching the controller limit. Controller
# limits and the physical emergency stop remain the primary safeguards.
LIMIT_MARGIN = 5.0
CARTESIAN_DIRECTIONS = frozenset(("X", "Y", "Z", "Yaw", "Pitch", "Roll"))
CARTESIAN_FRAMES = frozenset((2, 3, 5))  # World, Tool, Base
LINUX_SPEEDS = range(1, 101)
logger = logging.getLogger(__name__)


class LinuxManual(Manual):
    def __init__(self, panel):
        super().__init__(panel)
        from .ms6mt_jog_gripper import JogGripper
        self.gripper = JogGripper(self)
        self.hold = None

    def release(self):
        errors = []
        try:
            self.gripper.close()
        except Exception as exc:
            errors.append(exc)
        try:
            if self.hold is not None:
                self.end_hold()
        except Exception as exc:
            errors.append(exc)
        try:
            super().release()
        except Exception as exc:
            errors.append(exc)
        if errors:
            raise errors[0]

    def _attach(self, clean):
        # Match the working AnyGrasp path: the controller acknowledges
        # attach(), while this firmware's separate readback can return zero.
        # A nonzero ID for another robot is still an explicit conflict.
        clean.callback(lambda: checked(self.r.detach(timeout=600)))
        checked(self.r.attach(timeout=800))
        attached_id = self.r.get_attached_id(timeout=500)
        if type(attached_id) is not int or attached_id not in (0, 1):
            raise Refused(f"绑定编号冲突：请求机器人 1，控制柜返回 {attached_id}；未发送运动命令。")
    def status(self, *, holding=None, **kwargs):
        if holding is None:
            holding = self.hold is not None
        state = super().status(holding=holding, **kwargs)
        # Some controllers remain in "ready" (1) while stationary. Motion
        # commands still require fresh, stable position feedback below.
        if self.gripper.fault:
            state["blocks"].append("夹爪状态异常，运动已锁定")
        elif self.gripper.feedback is not None and self.gripper.feedback.grip == 0:
            state["blocks"].append("夹爪正在运动")
        return {**state, "continuous_jog": True, "gripper": self.gripper.snapshot()}

    def _check_ready_stationary(self, state, cancelled=lambda: False):
        if state["moving"] != 1:
            return
        reference = state["pose"]
        for _ in range(3):
            if cancelled():
                raise Refused("Jog 已取消。")
            time.sleep(.07)
            current = list(self.robot.positions().values())
            info = self.robot.info
            if (info["power"] != 1 or info["home"] != 1 or info["moving"] not in (0, 1)
                    or info["drag"] != 0 or info["recording"] != 0
                    or len(current) != 6
                    or any(not math.isfinite(b) or abs(a-b) > .03
                           for a, b in zip(reference, current, strict=True))):
                raise Refused("准备状态下关节反馈不稳定，Jog 已锁定。")

    def acquire(self, phrase=None):
        # Linux UI uses an explicit power/control button rather than typed text.
        return super().acquire("MS6MT")

    def power_on_direct(self):
        acquired_here = False
        if not self.owned:
            self.acquire()
            acquired_here = True
        try:
            request = self.prepare({"op": "on"})
            self.confirm(request["token"])
        except Exception:
            if acquired_here:
                self.release()
            raise

    def cartesian(self):
        """Return raw controller TCP feedback with its observed frame, read-only."""
        frame = self.r.get_frame_type(timeout=500)
        if frame not in (1, 2, 3, 4, 5):
            raise RuntimeError("控制柜坐标系无效。")
        pose = self.r.get_cartesian_pos(timeout=600)
        values = [float(getattr(pose, key)) for key in ("x", "y", "z", "yaw", "pitch", "roll")]
        if not all(map(math.isfinite, values)) or self.r.get_frame_type(timeout=500) != frame:
            raise RuntimeError("笛卡尔反馈无效或坐标系发生变化。")
        return {"values": values, "frame": frame, "sampled": time.time()}

    def _step_parameters(self, cmd):
        axis, frame = cmd.get("axis"), cmd.get("frame")
        if type(axis) is int and axis in range(1, 7) and frame is None:
            name, selected = f"J{axis}", 1
        elif type(axis) is str and axis in CARTESIAN_DIRECTIONS and type(frame) is int and frame in CARTESIAN_FRAMES:
            name, selected = axis, frame
        else:
            raise Refused("寸动轴或坐标系无效。")
        direction, distance, speed = cmd.get("direction"), cmd.get("distance"), cmd.get("speed")
        if (type(direction) is not int or direction not in (-1, 1)
                or type(distance) not in (int, float) or distance not in (.1, .2, .5)
                or type(speed) is not int or speed not in LINUX_SPEEDS):
            raise Refused("寸动方向、步距或速度无效。")
        return name, selected, direction, float(distance), speed

    def prepare(self, cmd):
        if cmd.get("op") == "step":
            raise Refused("Ubuntu 使用控制柜原生寸动，请重新选择。")
        if cmd.get("op") != "native_step":
            return super().prepare(cmd)
        self.pending = None
        self.guard()
        self._step_parameters(cmd)
        self.refresh_limits()
        state = self.status()
        if state["blocks"] or state["power"] != 1 or state["home"] != 1:
            raise Refused("请确认手动模式、上电、回零及安全状态。")
        if any(not lo + LIMIT_MARGIN <= value <= hi - LIMIT_MARGIN
               for value, (lo, hi) in zip(state["pose"], self.limits, strict=True)):
            raise Refused("关节过于接近限位。")
        token = secrets.token_urlsafe(18)
        self.pending = (token, time.monotonic(), cmd.copy(), state["pose"])
        return {**cmd, "token": token, "pose": state["pose"]}

    def confirm(self, token):
        if not self.pending or self.pending[2].get("op") != "native_step":
            return super().confirm(token)
        pending, self.pending = self.pending, None
        if token != pending[0] or time.monotonic() - pending[1] > 8:
            raise Refused("确认已失效，请重新选择。")
        self.guard()
        self.refresh_limits()
        state = self.status()
        if state["blocks"] or state["power"] != 1 or state["home"] != 1:
            raise Refused("寸动条件已改变。")
        if any(abs(a-b) > .03 for a, b in zip(pending[3], state["pose"], strict=True)):
            raise Refused("位置已经变化，请重新确认。")
        if any(not lo + LIMIT_MARGIN <= value <= hi - LIMIT_MARGIN
               for value, (lo, hi) in zip(state["pose"], self.limits, strict=True)):
            raise Refused("关节过于接近限位。")
        self._check_ready_stationary(state, self.stop_requested.is_set)
        self.native_step(pending[2], state, pending[1] + 8)

    def _wait_stopped(self):
        deadline = time.monotonic() + 2.0
        reference = None
        stable_since = None
        while True:
            state = self.r.get_state(timeout=500)
            jog = list(self.r.get_jog_mode(timeout=500))
            if len(state) >= 3 and len(jog) >= 2 and jog[1] == 0:
                if state[2] == 0:
                    return
                if state[2] == 1:
                    pose = list(self.robot.positions().values())
                    if len(pose) == 6 and all(map(math.isfinite, pose)):
                        if reference is None or any(abs(a-b) > .03 for a, b in zip(reference, pose, strict=True)):
                            reference, stable_since = pose, time.monotonic()
                        elif stable_since is not None and time.monotonic() - stable_since >= .3:
                            return
                else:
                    reference = stable_since = None
            else:
                reference = stable_since = None
            if time.monotonic() >= deadline:
                raise RuntimeError("未确认 Jog 停止，请立即核对控制柜。")
            time.sleep(.05)

    def native_step(self, cmd, state, deadline):
        name, selected, direction, distance, speed = self._step_parameters(cmd)
        r = self.r
        with ExitStack() as clean:
            self._attach(clean)
            old_frame = r.get_frame_type(timeout=500)
            if old_frame not in (1, 2, 3, 4, 5):
                raise RuntimeError("未知坐标系。")
            if old_frame != selected:
                clean.callback(lambda: checked(r.set_frame_type(old_frame, timeout=600)))
                checked(r.set_frame_type(selected, timeout=500))
            old_distance = r.get_jog_distance(timeout=500)
            if not math.isfinite(old_distance) or old_distance < 0:
                raise RuntimeError("无法读取原寸动步距。")
            clean.callback(lambda: checked(r.set_jog_mode(1, False, timeout=600)))
            clean.callback(lambda: checked(r.set_jog_distance(old_distance, timeout=600)))
            clean.callback(lambda: checked(r.move_stop_jog(timeout=500)))
            checked(r.set_jog_mode(1, True, timeout=600))
            checked(r.set_jog_distance(distance, timeout=500))
            if (r.get_frame_type(timeout=500) != selected or list(r.get_jog_mode(timeout=500))[:2] != [1, 1]
                    or not math.isclose(r.get_jog_distance(timeout=500), distance, abs_tol=1e-6)):
                raise RuntimeError("寸动设置回读不一致。")
            self.guard()
            fresh = self.status(inching=True)
            if fresh["blocks"] or fresh["power"] != 1 or fresh["home"] != 1:
                raise RuntimeError("寸动条件已改变。")
            if any(abs(a-b) > .03 for a, b in zip(state["pose"], fresh["pose"], strict=True)):
                raise RuntimeError("寸动准备期间位置已变化。")
            if self.stop_requested.is_set() or time.monotonic() > deadline:
                raise Refused("寸动已取消或确认过期。")
            checked(r.move_along(name, float(direction * speed), timeout_ms=1000, timeout=600))
            # Bounded controller timeout; release/close interrupts this wait.
            self.stop_requested.wait(.8)
        self._wait_stopped()
        self.message = "寸动命令已结束，请核对实际位置。"

    def _hold_parameters(self, cmd):
        axis, frame = cmd.get("axis"), cmd.get("frame")
        if type(axis) is int and axis in range(1, 7) and frame is None:
            name, selected, index = f"J{axis}", 1, axis - 1
        elif type(axis) is str and axis in CARTESIAN_DIRECTIONS and type(frame) is int and frame in CARTESIAN_FRAMES:
            name, selected, index = axis, frame, None
        else:
            raise Refused("Jog 轴或坐标系无效。")
        direction, speed = cmd.get("direction"), cmd.get("speed")
        if (type(direction) is not int or direction not in (-1, 1)
                or type(speed) is not int or speed not in LINUX_SPEEDS):
            raise Refused("方向或速度无效。")
        return name, selected, index, direction, speed

    def start_hold(self, cmd, stopped, live):
        if self.hold is not None:
            raise RuntimeError("已有连续 Jog 会话。")
        jog_axis, jog_frame, index, direction, speed = self._hold_parameters(cmd)
        self.refresh_limits()
        self.guard()
        state = self.status()
        if state["blocks"] or state["power"] != 1 or state["home"] != 1:
            raise Refused("请确认手动模式、上电、回零及安全状态。")
        if any(not lo + LIMIT_MARGIN <= value <= hi - LIMIT_MARGIN
               for value, (lo, hi) in zip(state["pose"], self.limits, strict=True)):
            raise Refused("关节过于接近限位，连续 Jog 已停止。")
        self._check_ready_stationary(state, lambda: stopped.is_set() or not live())
        target = cmd.get("target")
        if target is not None:
            if index is None or type(target) not in (int, float) or not math.isfinite(target):
                raise Refused("目标角度无效。")
            lo, hi = self.limits[index]
            if not lo + LIMIT_MARGIN <= target <= hi - LIMIT_MARGIN:
                raise Refused("目标角度过于接近限位。")
            delta = target - state["pose"][index]
            if abs(delta) <= .05:
                self.message = "已接近目标，请核对实际角度。"
                return "target"
            if direction != (1 if delta > 0 else -1):
                raise Refused("目标方向已变化，请重新按住。")
        if stopped.is_set() or not live():
            return "stopped"
        r = self.r
        clean = ExitStack()
        try:
            self._attach(clean)
            frame = r.get_frame_type(timeout=500)
            if frame not in (1, 2, 3, 4, 5):
                raise RuntimeError("未知坐标系。")
            if frame != jog_frame:
                clean.callback(lambda: checked(r.set_frame_type(frame, timeout=600)))
                checked(r.set_frame_type(jog_frame, timeout=500))
            # Register cleanup before activation, including on a timed-out reply.
            clean.callback(lambda: checked(r.set_jog_mode(0, False, timeout=600)))
            clean.callback(lambda: checked(r.move_stop_jog(timeout=500)))
            checked(r.set_jog_mode(0, True, timeout=600))
            if r.get_frame_type(timeout=500) != jog_frame or list(r.get_jog_mode(timeout=500))[:2] != [0, 1]:
                raise RuntimeError("Jog 坐标系或连续模式回读不一致。")
            self.guard()
            fresh = self.status(holding=True)
            if fresh["blocks"] or fresh["power"] != 1 or fresh["home"] != 1:
                raise RuntimeError("Jog 条件已改变。")
            if any(abs(a - b) > .03 for a, b in zip(state["pose"], fresh["pose"], strict=True)):
                raise Refused("Jog 准备期间关节位置已变化。")
            if any(not lo + LIMIT_MARGIN <= value <= hi - LIMIT_MARGIN
                   for value, (lo, hi) in zip(fresh["pose"], self.limits, strict=True)):
                raise Refused("关节过于接近限位。")
            if stopped.is_set() or not live():
                clean.close()
                return "stopped"
            speed_now = speed
            slow = False
            if target is not None:
                remaining = direction * (target - fresh["pose"][index])
                if remaining <= .05:
                    clean.close()
                    self.message = "已接近目标，请核对实际角度。"
                    return "target"
                if remaining < SLOW_BAND_DEG:
                    speed_now = min(speed, max(speed * SLOW_FACTOR, MIN_SLOW_SPEED))
                    slow = True
            logger.info("MS6MT Jog: sending axis=%s direction=%s speed=%s", jog_axis, direction, speed_now)
            checked(r.move_along(jog_axis, float(direction * speed_now), timeout_ms=0, timeout=600))
            now = time.monotonic()
            self.hold = {
                "stack": clean, "axis": jog_axis, "direction": direction,
                "speed": speed, "target": target, "index": index, "slow": slow,
                "speed_sent": direction * speed_now,
                "last_value": fresh["pose"][index] if index is not None else None,
                "last_time": now,
            }
            return None
        except BaseException:
            try:
                clean.close()
            except Exception as exc:
                logger.exception("MS6MT Jog cleanup failed")
                raise RuntimeError(f"停止 Jog 未确认：{exc}") from exc
            raise

    def tick_hold(self, state, stopped=None):
        hold = self.hold
        if hold is None or (stopped is not None and stopped.is_set()):
            return "stopped"
        if state["blocks"]:
            raise Refused("；".join(state["blocks"]))
        if state["power"] != 1 or state["home"] != 1:
            raise Refused("供电或回零状态异常，连续 Jog 已停止。")
        pose = state["pose"]
        if len(pose) != 6 or any(not math.isfinite(value) for value in pose):
            raise RuntimeError("关节反馈无效，已停止连续 Jog。")
        if any(not lo + LIMIT_MARGIN <= value <= hi - LIMIT_MARGIN
               for value, (lo, hi) in zip(pose, self.limits, strict=True)):
            raise Refused("关节过于接近限位，连续 Jog 已停止。")
        speed_now = hold["speed"]
        if hold["target"] is not None:
            value = pose[hold["index"]]
            now = time.monotonic()
            dt = now - hold["last_time"]
            velocity = abs(value - hold["last_value"]) / dt if dt > .001 else 0.
            hold["last_value"], hold["last_time"] = value, now
            remaining = hold["direction"] * (hold["target"] - value)
            if remaining <= max(.05, velocity * STOP_LEAD_S):
                return "target"
            if remaining < SLOW_BAND_DEG:
                hold["slow"] = True
        if hold["slow"]:
            speed_now = min(hold["speed"], max(hold["speed"] * SLOW_FACTOR, MIN_SLOW_SPEED))
        signed = hold["direction"] * speed_now
        # The controller rejects repeating the same move_along (-5252); keep
        # the timeout_ms=0 jog running and only resend when speed changes.
        if abs(signed - hold["speed_sent"]) > 1e-9:
            self.guard()
            checked(self.r.move_along(hold["axis"], float(signed), timeout_ms=0, timeout=600))
            hold["speed_sent"] = signed
        return None

    def end_hold(self, message="连续 Jog 已停止。"):
        hold, self.hold = self.hold, None
        if hold is None:
            return
        error = None
        try:
            hold["stack"].close()
        except Exception as exc:
            error = exc
        try:
            self._wait_stopped()
        except Exception as exc:
            if error is None:
                error = exc
        self.message = message
        if error is not None:
            raise error


async def commands(ws, arm, twin=None):
    inbox = asyncio.Queue(maxsize=1)
    closed = asyncio.Event()
    hold = {"id": None, "until": 0., "stop": threading.Event()}
    busy = False
    last_seen = time.monotonic()

    def stop_hold():
        hold["stop"].set()
        hold["id"] = None
        hold["until"] = 0.

    def live():
        return not closed.is_set() and hold["id"] is not None and time.monotonic() < hold["until"]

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
                if op in ("stop", "close"):
                    return
                if op == "hold_stop":
                    if msg.get("id") == hold["id"]:
                        stop_hold()
                        if not inbox.empty():
                            queued = inbox.get_nowait()
                            if queued.get("op") != "hold_start" or queued.get("id") != msg.get("id"):
                                inbox.put_nowait(queued)
                    continue
                if op == "hold_ping":
                    if msg.get("id") == hold["id"] and not hold["stop"].is_set():
                        hold["until"] = time.monotonic() + HOLD_LEASE
                    continue
                if busy or inbox.full() or hold["id"] is not None:
                    # A release and another press can overtake the worker's
                    # previous request. Ignore the overlap instead of closing
                    # the entire control session.
                    continue
                if op == "hold_start":
                    ident = msg.get("id")
                    if not isinstance(ident, str) or not 1 <= len(ident) <= 80:
                        return
                    hold.update(id=ident, until=time.monotonic()+HOLD_LEASE, stop=threading.Event())
                inbox.put_nowait(msg)
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError):
            pass
        finally:
            stop_hold()
            closed.set()
            arm.stop_requested.set()
            if hasattr(arm, "gripper"):
                arm.gripper.interrupt()

    reader = asyncio.create_task(receive())
    payload = None
    active = None
    holding = False
    cartesian = None
    next_cartesian = 0.
    next_gripper = 0.
    try:
        while not closed.is_set():
            if (hasattr(arm, "gripper") and arm.gripper.channel is not None
                    and time.monotonic() >= next_gripper):
                try:
                    await run_in_threadpool(arm.gripper.refresh)
                except Refused as exc:
                    logger.info("MS6MT Jog refused: %s", exc)
                    arm.message = str(exc)
                next_gripper = time.monotonic() + .7
            status = await run_in_threadpool(arm.status)
            if hasattr(arm, "cartesian") and time.monotonic() >= next_cartesian:
                try:
                    cartesian = await run_in_threadpool(arm.cartesian)
                except Exception:
                    cartesian = None
                next_cartesian = time.monotonic() + .5
            status["cartesian"] = cartesian
            if closed.is_set():
                break
            if twin is not None:
                status["bodies"] = twin.project([*status["pose"], None])
            await asyncio.wait_for(ws.send_json({"state": status}), 1)
            if active is not None:
                active_id = active["id"]
                if hold["id"] != active_id:
                    if holding:
                        message = ("已停止，请核对实际角度。" if active.get("target") is not None
                                   else "连续 Jog 已停止。")
                        try:
                            await run_in_threadpool(arm.end_hold, message)
                        except Exception as exc:
                            logger.exception("MS6MT Jog stop failed")
                            if not closed.is_set():
                                await asyncio.wait_for(ws.send_json({"warning": f"停止 Jog 未确认：{exc}",
                                                                    "hold_stopped": True}), 1)
                        holding = False
                    active = None
                    continue
                if not live() or hold["stop"].is_set():
                    expired = not live()
                    if holding:
                        message = ("已停止，请核对实际角度。" if active.get("target") is not None
                                   else "连续 Jog 已停止。")
                        try:
                            await run_in_threadpool(arm.end_hold, message)
                        except Exception as exc:
                            await asyncio.wait_for(ws.send_json({"warning": f"停止 Jog 未确认：{exc}",
                                                                "hold_stopped": True}), 1)
                            raise
                        holding = False
                    stop_hold()
                    active = None
                    if expired and not closed.is_set():
                        await asyncio.wait_for(ws.send_json({"warning": "Jog 心跳超时，已停止。",
                                                            "hold_stopped": True}), 1)
                    continue
                live_now = lambda: live() and hold["id"] == active_id
                try:
                    if not holding:
                        outcome = await run_in_threadpool(arm.start_hold, active, hold["stop"], live_now)
                        if outcome is None:
                            holding = True
                    else:
                        outcome = await run_in_threadpool(arm.tick_hold, status, hold["stop"])
                    if outcome == "target":
                        if holding:
                            await run_in_threadpool(arm.end_hold, "已接近目标，请核对实际角度。")
                            holding = False
                        if hold["id"] == active_id:
                            stop_hold()
                            active = None
                            if not closed.is_set():
                                await asyncio.wait_for(ws.send_json({"hold_stopped": True,
                                                                    "notice": "已停止，请核对实际角度。"}), 1)
                        else:
                            active = None
                    elif outcome == "stopped":
                        if holding:
                            await run_in_threadpool(arm.end_hold)
                            holding = False
                        if hold["id"] == active_id:
                            stop_hold()
                        active = None
                except Refused as exc:
                    if holding:
                        try:
                            await run_in_threadpool(arm.end_hold)
                        except Exception as stop_exc:
                            exc = Refused(f"{exc}；停止 Jog 未确认：{stop_exc}")
                        holding = False
                    if hold["id"] == active_id:
                        stop_hold()
                    active = None
                    if not closed.is_set():
                        await asyncio.wait_for(ws.send_json({"warning": str(exc),
                                                            "hold_stopped": True}), 1)
                except BaseException:
                    if holding:
                        try:
                            await run_in_threadpool(arm.end_hold)
                        except Exception:
                            logger.exception("MS6MT Jog stop failed")
                        holding = False
                    stop_hold()
                    active = None
                    raise
                await asyncio.sleep(.05)
                continue
            try:
                cmd = await asyncio.wait_for(inbox.get(), .06 if twin is not None and not arm.owned else .15)
            except asyncio.TimeoutError:
                continue
            if closed.is_set() or time.monotonic()-last_seen > LEASE:
                break
            busy = True
            reply = {"ack": True}
            try:
                op = cmd.get("op")
                if op == "gravity_readiness":
                    reply["gravity_readiness"] = await run_in_threadpool(arm.gravity_readiness)
                elif op.startswith("payload_"):
                    try:
                        if payload is None:
                            payload = await run_in_threadpool(PayloadState, arm.robot)
                        reply["payload"] = await run_in_threadpool(handle_payload_op, payload, op, cmd)
                    except Exception as exc:
                        reply["warning"] = friendly(exc)
                elif op == "hold_start":
                    if live():
                        active = cmd
                elif op == "claim":
                    await run_in_threadpool(arm.acquire, cmd.get("phrase"))
                elif op == "release":
                    await run_in_threadpool(arm.release)
                elif op == "power_on_direct":
                    await run_in_threadpool(arm.power_on_direct)
                elif op == "gripper_connect":
                    await run_in_threadpool(arm.gripper.connect)
                elif op == "gripper_disconnect":
                    await run_in_threadpool(arm.gripper.close)
                elif op == "gripper_step":
                    job = asyncio.create_task(run_in_threadpool(arm.gripper.step, cmd.get("direction")))
                    try:
                        while not job.done():
                            await asyncio.wait({job}, timeout=.3)
                            if not job.done() and not closed.is_set():
                                update = await run_in_threadpool(arm.status)
                                update["cartesian"] = cartesian
                                if twin is not None:
                                    update["bodies"] = twin.project([*update["pose"], None])
                                await asyncio.wait_for(ws.send_json({"state": update}), 1)
                    except BaseException:
                        arm.stop_requested.set()
                        arm.gripper.interrupt()
                        await asyncio.gather(job, return_exceptions=True)
                        raise
                    await job
                elif op in ("on", "off", "step", "native_step"):
                    reply["confirm"] = await run_in_threadpool(arm.prepare, cmd)
                elif op == "confirm":
                    await run_in_threadpool(arm.confirm, cmd.get("token"))
                elif op == "cancel":
                    arm.pending = None
                else:
                    raise Refused("不支持的请求。")
            except Refused as exc:
                reply["warning"] = str(exc)
            finally:
                busy = False
            if not closed.is_set():
                await asyncio.wait_for(ws.send_json(reply), 1)
    finally:
        stop_hold()
        arm.stop_requested.set()
        if holding and hasattr(arm, "end_hold"):
            try:
                await run_in_threadpool(arm.end_hold)
            except Exception:
                logger.exception("MS6MT Jog stop failed")
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)
