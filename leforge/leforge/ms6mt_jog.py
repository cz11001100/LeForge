"""Local Pallas manual inching. No PGIA, mode switching, homing or automatic power."""
import asyncio
import math
import os
import secrets
import sys
import threading
import time

from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from .ms6mt_panel import Panel, Twin, _LOCAL, friendly, router
from lerobot.robots.ms6mt.robot import checked

STEPS = (.1, .2, .5)
SPEEDS = (1, 2, 3, 4, 5)
JOG_MS = 500
LEASE = 3.0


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

    def status(self, *, inching=False, holding=False):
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
        if mode != 2 or safety[5] != 2:
            blocks.append("控制柜须处于手动模式")
        if safety[0] != 0 or safety[1] != 0:
            blocks.append("急停或保护停信号有效")
        if safety[2] != 0:
            blocks.append("三段开关未处于中间档")
        if not normal or info["drag"] != 0 or info["recording"] != 0:
            blocks.append("非普通模式、拖动或轨迹记录中")
        if info["moving"] not in (0, 1) and not (holding and info["moving"] == 2):
            blocks.append("机械臂未静止")
        if inching and jog[:2] != [1, 1]:
            blocks.append("寸动模式已改变")
        elif holding and jog[:2] != [0, 1]:
            blocks.append("连续 Jog 模式已改变")
        elif not inching and not holding and jog[1] != 0:
            blocks.append("已有 Jog 会话")
        if errors:
            blocks.append("控制柜有报警")
        return dict(pose=pose, power=info["power"], home=info["home"], moving=info["moving"],
                    safety=safety, mode=mode, limits=self.limits, alarms=errors[:10],
                    blocks=blocks, owned=self.owned, enabled=enabled(), sampled=time.time(),
                    message=self.message)

    def gravity_readiness(self):
        """Read vendor configuration only. Does not determine safe entry or change modes."""
        result = {"sampled": time.time(), "sdk": self.robot.info.get("sdk"),
                  "firmware": self.robot.info.get("firmware"), "values": {}, "errors": {}}
        for key, method, length in (("control_mode", "get_mode", None),
                                    ("mount_pose", "get_mount_pos", 6),
                                    ("payload", "get_payload", 10)):
            try:
                value = getattr(self.r, method)(timeout=300)
                if length is None:
                    if type(value) is not int or value not in (0, 1, 2):
                        raise ValueError("控制模式读数无效")
                else:
                    value = list(value)
                    if len(value) != length or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value):
                        raise ValueError("参数数量或数值无效")
                result["values"][key] = value
            except Exception as exc:
                result["values"][key] = None
                result["errors"][key] = friendly(exc)
        return result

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
        checked(self.r.set_jog_mode(1, False, timeout=600))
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
        if state["blocks"]:
            raise Refused("；".join(state["blocks"]))
        if op == "on":
            if state["power"] != 0 or state["moving"] != 0:
                raise Refused("当前状态不允许上电。")
            return
        if op != "step" or state["power"] != 1 or state["home"] != 1:
            raise Refused("点动要求上电且已回零。")
        axis, delta, speed = cmd.get("axis"), cmd.get("delta"), cmd.get("speed")
        if (type(axis) is not int or not 1 <= axis <= 6 or type(delta) not in (int, float)
                or abs(delta) not in STEPS or type(speed) is not int or speed not in SPEEDS):
            raise Refused("关节、步长或速度无效。")
        for i, (value, (lo, hi)) in enumerate(zip(state["pose"], self.limits, strict=True)):
            if not lo <= value <= hi or not lo <= value+(delta if axis == i+1 else 0) <= hi:
                raise Refused(f"J{i+1} 当前位置或目标超出允许范围。")

    def prepare(self, cmd):
        self.pending = None
        self.guard()
        state = self.status()
        self.verify(cmd, state)
        token = secrets.token_urlsafe(18)
        self.pending = (token, time.monotonic(), cmd.copy(), state["pose"])
        return {**cmd, "token": token, "pose":state["pose"]}

    def confirm(self, token):
        pending, self.pending = self.pending, None
        if not pending or token != pending[0] or time.monotonic()-pending[1] > 8:
            raise Refused("确认已失效，请重新选择。")
        _, issued, cmd, origin = pending
        self.confirm_deadline = min(issued + 8, time.monotonic() + 3)
        self.guard()
        if cmd["op"] == "step":
            self.refresh_limits()
        state = self.status()
        self.verify(cmd, state)
        if max(abs(a-b) for a,b in zip(origin,state["pose"],strict=True)) > .03:
            raise Refused("位置已经变化，请重新确认。")
        if self.stop_requested.is_set() or time.monotonic() > self.confirm_deadline:
            raise Refused("动作已取消或确认已过期。")
        if cmd["op"] == "step":
            self.inch(cmd, state)
            return
        on = cmd["op"] == "on"
        checked(self.c.set_power_enable(on, robot_id=1, timeout=1200))
        deadline = time.monotonic()+5
        while time.monotonic()<deadline:
            if self.r.get_state(timeout=500)[0] == int(on):
                self.message = "已确认上电。" if on else "已确认下电。"
                return
            time.sleep(.15)
        raise RuntimeError("供电结果未确认，禁止重复发送，请检查控制柜。")

    def inch(self, cmd, state):
        if time.monotonic()-self.last_step < 1:
            raise Refused("请等待前一次点动结束。")
        axis, delta = cmd["axis"], cmd["delta"]
        r = self.r
        try:
            checked(r.attach(timeout=800))
            self.attached = True
            if r.get_attached_id(timeout=500) != 1:
                raise RuntimeError("无法确认机器人 1 的绑定，禁止点动。")
            frame = r.get_frame_type(timeout=500)
            if frame not in (1,2,3,4,5):
                raise RuntimeError("未知坐标系。")
            if frame != 1:
                self.old_frame = frame
                checked(r.set_frame_type(1,timeout=500))
            self.jog = True
            checked(r.set_jog_mode(1,True,timeout=600))
            previous = r.get_jog_distance(timeout=500)
            if not math.isfinite(previous) or previous < 0:
                raise RuntimeError("无法读取原寸动步长。")
            self.distance = previous
            checked(r.set_jog_distance(abs(delta),timeout=500))
            if (r.get_frame_type(timeout=500) != 1 or list(r.get_jog_mode(timeout=500))[:2] != [1,1]
                    or not math.isclose(r.get_jog_distance(timeout=500), abs(delta), abs_tol=1e-6)):
                raise RuntimeError("轴坐标、寸动模式或步长回读不一致。")
            self.guard()
            fresh = self.status(inching=True)
            if fresh["blocks"]:
                raise RuntimeError("点动条件已改变。")
            if fresh["power"] != 1 or fresh["home"] != 1:
                raise RuntimeError("供电或回零状态异常。")
            start = fresh["pose"]
            if any(abs(a-b)>.03 for a,b in zip(start,state["pose"],strict=True)):
                raise RuntimeError("准备期间位置已变化。")
            target = start[axis-1]+delta
            low,high = self.limits[axis-1]
            if (not low <= target <= high or self.stop_requested.is_set()
                    or time.monotonic() > self.confirm_deadline):
                raise RuntimeError("已取消、确认过期或目标超出限位。")
            if r.get_attached_id(timeout=500) != 1 or self.stop_requested.is_set() or time.monotonic() > self.confirm_deadline:
                raise RuntimeError("绑定或点动确认已失效。")
            self.last_step=time.monotonic()
            checked(r.move_along(f"J{axis}", math.copysign(cmd["speed"], delta),
                                 timeout_ms=JOG_MS,timeout=600))
            # The controller deadline bounds this single pulse even if the client disappears.
            self.stop_requested.wait(max(0., JOG_MS/1000-(time.monotonic()-self.last_step)))
        finally:
            self.end_jog()
        actual = list(self.robot.positions().values())
        if self.stop_requested.is_set():
            self.message = "已请求停止，核对现场和实际角度后再操作。"
            return
        if abs(actual[axis-1]-target)>.04 or any(
                abs(a-b)>.04 for i,(a,b) in enumerate(zip(actual,start)) if i!=axis-1):
            raise RuntimeError("反馈与目标不符，本次连接已锁定，请核对现场。")
        self.message = f"J{axis} 到位，反馈 {actual[axis-1]:.3f}°。"


async def _commands(ws, arm, twin=None):
    from .ms6mt_payload import PayloadState, handle_payload_op
    inbox = asyncio.Queue(maxsize=1)
    closed = asyncio.Event()
    busy = False
    last_seen = time.monotonic()
    payload = None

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
                    arm.stop_requested.set()
                    return
                if busy or inbox.full():
                    return
                inbox.put_nowait(msg)
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError):
            pass
        finally:
            closed.set()
            arm.stop_requested.set()

    reader = asyncio.create_task(receive())
    try:
        while not closed.is_set():
            status = await run_in_threadpool(arm.status)
            if closed.is_set():
                break
            if twin is not None:
                # Same sample as the status panel. No gripper feedback on this channel.
                status["bodies"] = twin.project([*status["pose"], None])
            await asyncio.wait_for(ws.send_json({"state":status}),1)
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
                if op == "gravity_readiness":
                    reply["gravity_readiness"] = await run_in_threadpool(arm.gravity_readiness)
                elif op.startswith("payload_"):
                    try:
                        if payload is None:
                            payload = await run_in_threadpool(PayloadState, arm.robot)
                        reply["payload"] = await run_in_threadpool(handle_payload_op, payload, op, cmd)
                    except Exception as exc:
                        reply["warning"] = friendly(exc)
                elif op == "claim":
                    await run_in_threadpool(arm.acquire,cmd.get("phrase"))
                elif op == "release":
                    await run_in_threadpool(arm.release)
                elif op in ("on","off","step"):
                    reply["confirm"] = await run_in_threadpool(arm.prepare,cmd)
                elif op == "confirm":
                    await run_in_threadpool(arm.confirm,cmd.get("token"))
                elif op == "cancel":
                    arm.pending = None
                else:
                    raise Refused("不支持的请求。")
            except Refused as exc:
                reply["warning"] = str(exc)
            finally:
                busy = False
            if not closed.is_set():
                await asyncio.wait_for(ws.send_json(reply),1)
    finally:
        arm.stop_requested.set()
        reader.cancel()
        await asyncio.gather(reader,return_exceptions=True)


@router.get("/ms6mt-jog-platform")
def jog_platform():
    return {"platform": "linux" if sys.platform == "linux" else "windows" if sys.platform == "win32" else "unsupported"}


def jog_implementation():
    if sys.platform == "linux":
        from .ms6mt_jog_linux import LinuxManual, commands
        return LinuxManual, commands
    if sys.platform == "win32":
        from .ms6mt_jog_windows import Manual as WindowsManual, _commands
        return WindowsManual, _commands
    raise Refused("当前系统不支持 MS6MT 点动。")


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
        implementation, commands = jog_implementation()
        arm = await run_in_threadpool(implementation, panel)
        await commands(ws, arm, twin)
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
