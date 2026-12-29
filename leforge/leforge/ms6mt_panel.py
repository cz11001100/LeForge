"""A local-only MS6MT workbench. One tab owns one explicit SDK session."""
from __future__ import annotations

import asyncio
import base64
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from .robot_factory import create_robot

router = APIRouter()
_EXCLUSIVE = threading.Lock()
_LOCAL = {"localhost", "127.0.0.1"}
FPS = 5


def save_episode(samples, keys, mode, task):
    if mode != "monitor" or len(samples)<2:
        raise ValueError("仅允许保存真实监测数据。")
    from .ms6mt_data import KEYS, save
    if list(keys)!=KEYS:
        raise ValueError("需要完整七轴反馈。")
    return save([(t,pose,None,rgb) for t,pose,rgb in samples],task,"monitor")


def friendly(exc):
    s = str(exc)
    if "-20039" in s:
        return "Pallas -20039 指令超时。检查 192.168.10.200 网线、控制柜地址及本机网卡路由。"
    if "-560" in s:
        return "控制柜提示未绑定机器人（-560）。点动或回零时会自动绑定，请刷新后重试；若仍失败请检查连接状态。"
    if "-118" in s:
        return "控制柜返回 -118（无执行权限）。请核对控制柜的远程访问权限和其他连接；若刚启动，可稍后手动重试。"
    if "-138" in s:
        return "控制权被占用。请先核对示教器或其他软件的连接。"
    return s[:400] or type(exc).__name__


class Panel:
    def __init__(self):
        self.robot = None
        self.samples = None
        self.token = ""
        self.issued = 0.
        self.task = ""
        self.owned = False

    def close(self):
        self.samples = None
        self.token = ""
        try:
            if self.robot:
                self.robot.disconnect()
        finally:
            self.robot = None
            if self.owned:
                _EXCLUSIVE.release()
                self.owned = False

    def start(self, data):
        if self.robot:
            raise ValueError("请先断开原连接。")
        mode = data["mode"]
        if mode not in ("preview", "read", "monitor", "control") or type(data.get("pgia", False)) is not bool:
            raise ValueError("无效模式。")
        if mode != "preview":
            from . import record, replay, rollout, teleoperate
            if (record.recording_active or replay.replay_active or rollout.inference_active
                    or teleoperate.teleoperation_active):
                raise RuntimeError("请先停止其他录制、遥操、回放或推理任务。")
            if not _EXCLUSIVE.acquire(blocking=False):
                raise RuntimeError("另一个窗口已连接真机。")
            self.owned = True
        cameras = {}
        camera = data.get("camera")
        if camera is not None:
            from lerobot.cameras.opencv import OpenCVCameraConfig
            from .record import _platform_backend
            if type(camera) is not int or camera not in range(10):
                raise ValueError("相机编号无效。")
            cameras["front"] = OpenCVCameraConfig(index_or_path=camera, width=640, height=480,
                                                 fps=30, backend=_platform_backend())
        self.robot = create_robot(backend="ms6mt", ms6mt_mode=mode, ms6mt_pgia=data.get("pgia", False),
                                  cameras=cameras)
        if mode == "control":
            self.robot.confirm_control(data.get("confirm", ""))
        self.robot.connect()

    def snapshot(self):
        r = self.robot
        observation = r.get_observation()
        pose = [observation[k] for k in r.keys]
        rgb = observation.get("front")
        now = time.monotonic()
        reply = {"pose": pose, "info": r.info.copy(), "preview": r.mode == "preview"}
        if rgb is not None:
            import cv2
            ok, buf = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR),
                                   [cv2.IMWRITE_JPEG_QUALITY, 75])
            if ok:
                reply["jpeg"] = base64.b64encode(buf).decode("ascii")
        if self.samples is not None:
            if not self.samples or now - self.samples[-1][0] >= .085:
                self.samples.append((now, pose, None if rgb is None else rgb.copy()))
            elapsed = now - self.samples[0][0]
            reply["seconds"] = round(elapsed, 1)
            if elapsed >= (20 if rgb is not None else 60):
                reply["saved"] = self.finish()
        reply["recording"] = self.samples is not None
        self.token = reply["token"] = secrets.token_hex(12)
        self.reported = pose
        self.issued = time.monotonic()
        return reply

    def finish(self):
        samples, self.samples = self.samples, None
        return save_episode(samples, self.robot.keys, self.robot.mode, self.task)

    def handle(self, data):
        try:
            op = data["op"]
            if op == "close":
                self.close()
                return {"closed": True}
            if op == "start":
                self.start(data)
                return self.snapshot()
            r = self.robot
            if not r:
                raise ValueError("请先选择连接模式。")
            extra = {}
            if op == "step":
                if (not self.token or data.get("token") != self.token
                        or time.monotonic() - self.issued > 1.2):
                    raise ValueError("位置反馈过期，已拒绝动作。")
                self.token = ""
                index, delta = data["index"], data["delta"]
                if type(index) is not int or not 0 <= index < len(r.keys):
                    raise ValueError("轴号无效。")
                if type(delta) not in (int, float) or abs(delta) not in ((1.,) if index == 6 else (.1, .5)):
                    raise ValueError("步长无效。")
                if r.mode == "control" and self.samples is not None:
                    raise ValueError("真机示教采样期间禁止下发动作。")
                goal = r.positions()
                if r.mode == "control" and any(abs(goal[k] - v) > .02
                                                for k, v in zip(r.keys, self.reported, strict=True)):
                    raise RuntimeError("机械臂在确认前位置发生变化，指令已取消。")
                goal[r.keys[index]] += delta
                r.send_action(goal)
            elif op == "record":
                if self.samples is not None:
                    raise ValueError("已在采样。")
                self.task = str(data.get("task", "")).strip()[:120] or "MS6MT joint demonstration"
                self.samples = []
            elif op == "save":
                if self.samples is None:
                    raise ValueError("未在录制。")
                extra["saved"] = self.finish()
            elif op == "discard":
                self.samples = None
            elif op != "read":
                raise ValueError("未知操作。")
            return {**self.snapshot(), **extra}
        except Exception as exc:
            note = friendly(exc)
            try:
                self.close()
            except Exception as cleanup:
                note += " / 释放连接失败 " + friendly(cleanup)
            return {"closed": True, "error": note}


class Twin:
    """Project measured angles directly. No physics stepping or target generation."""
    def __init__(self):
        import mujoco
        from .ms6mt_sim import model
        self.mj = mujoco
        self.model = model()
        self.data = mujoco.MjData(self.model)

    def project(self, pose):
        import numpy as np
        if len(pose) != 7 or not np.isfinite(pose[:6]).all():
            raise ValueError("关节反馈不完整")
        gap = pose[6]
        if gap is not None and not 0 <= gap <= 100:
            raise ValueError("夹爪开度无效")
        d = self.data
        d.qpos[:6] = np.deg2rad(pose[:6])
        d.qpos[6:8] = gap / 2000 if gap is not None else 0
        self.mj.mj_forward(self.model, d)
        count = 7 if gap is None else 9
        bodies = np.c_[d.xpos[1:1+count], d.xquat[1:1+count]]
        return bodies.tolist()


@router.websocket("/ws/ms6mt-twin/{name}")
async def twin_session(ws: WebSocket, name: str):
    await _stream(ws, name, True)


@router.websocket("/ws/ms6mt/{name}")
async def session(ws: WebSocket, name: str):
    await _stream(ws, name, False)


async def _stream(ws: WebSocket, name: str, twin: bool):
    from .utils.config import get_robot_record, is_valid_robot_name
    host = ws.headers.get("host", "")
    if (not ws.client or ws.client.host not in _LOCAL or host.split(":")[0] not in _LOCAL
            or ws.headers.get("origin") != "http://" + host):
        await ws.close(code=1008)
        return
    await ws.accept()
    panel = Panel()
    error = None
    try:
        record = get_robot_record(name) if is_valid_robot_name(name) else None
        if not record or record.get("model") != "ms6mt":
            raise ValueError("请选择已保存的 MS6MT 机器人。")
        # Old tabs and passive WebSocket opens must never implicitly acquire control.
        mode = await asyncio.wait_for(ws.receive_text(), 5)
        if mode != "monitor" and not (twin and mode == "read"):
            raise ValueError("仅支持读取反馈。")
        projection = await run_in_threadpool(Twin) if twin else None
        await run_in_threadpool(panel.start, {"mode": mode, "pgia": mode == "monitor"})
        while True:
            values = await run_in_threadpool(panel.robot.positions, display=True)
            packet = dict(pose=list(values.values()), info=panel.robot.info, sampled=time.time())
            if projection:
                if mode == "read":
                    packet["pose"].append(None)
                packet["bodies"] = projection.project(packet["pose"])
            await asyncio.wait_for(ws.send_json(packet), 2)
            # Require a live client. No actions, addresses or parameters accepted.
            request = await asyncio.wait_for(ws.receive_text(), 6)
            if request == "disconnect":
                break
            if request != "next":
                raise ValueError("仅允许读取状态。")
            await asyncio.sleep(.02 if twin else .35)
    except WebSocketDisconnect:
        return
    except asyncio.TimeoutError:
        error = "页面响应超时，已停止监测。"
    except Exception as exc:
        error = friendly(exc)
    finally:
        try:
            await run_in_threadpool(panel.close)
        except Exception as exc:
            import logging
            logging.exception("MS6MT cleanup failed")
            error = "释放连接异常，请检查控制柜。" + friendly(exc)
    try:
        await ws.send_json({"error": error} if error else {"released": True})
        await ws.close()
    except (RuntimeError, WebSocketDisconnect):
        pass
