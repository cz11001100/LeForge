"""Read-only PICO input monitor for the calibration page.

The companion project owns the bridge and fail-closed input validation. This
route never opens a robot connection or issues motor commands.
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
from pathlib import Path
import sys
import threading

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()
_monitor_lock = threading.Lock()


def pico_project_root() -> Path:
    configured = os.environ.get("LEFORGE_PICO_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(__file__).resolve().parents[3] / "pico-vr-teleop"


@router.websocket("/ws/pico-input")
async def pico_input(websocket: WebSocket) -> None:
    await websocket.accept()
    if not _monitor_lock.acquire(blocking=False):
        await websocket.send_json({"error": "PICO 输入正在被其他预览使用，请先关闭其他预览。"})
        await websocket.close()
        return
    process = None
    disconnect_task = None
    try:
        root = pico_project_root()
        monitor = root / "scripts/linux/inspect_input.py"
        bridge = root / "runtime/pico-linux/bin/pico_controller_bridge"
        if sys.platform != "linux" or not monitor.is_file() or not bridge.is_file():
            await websocket.send_json({"error": "未找到 Ubuntu PICO 组件；请设置 LEFORGE_PICO_ROOT 并运行 scripts/linux/setup_pico.sh。"})
            return
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-u", str(monitor), cwd=str(root),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        assert process.stdout is not None
        disconnect_task = asyncio.create_task(websocket.receive())
        while True:
            line_task = asyncio.create_task(process.stdout.readline())
            done, _ = await asyncio.wait(
                {line_task, disconnect_task}, timeout=2.0,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if disconnect_task in done:
                message = disconnect_task.result()
                if message.get("type") == "websocket.disconnect":
                    line_task.cancel()
                    await asyncio.gather(line_task, return_exceptions=True)
                    break
                disconnect_task = asyncio.create_task(websocket.receive())
            if line_task not in done:
                line_task.cancel()
                await asyncio.gather(line_task, return_exceptions=True)
                if not done:
                    await websocket.send_json({"error": "PICO 预览无响应，请检查服务。"})
                    break
                continue
            line = line_task.result()
            if not line:
                await websocket.send_json({"error": "PICO 预览已退出，请检查服务。"})
                break
            try:
                sample = json.loads(line)
                if not isinstance(sample, dict) or not {"left", "right"}.issubset(sample):
                    raise ValueError("unexpected frame")
            except (ValueError, UnicodeError):
                await websocket.send_json({"error": "PICO 预览输出无效，已断开。"})
                break
            await websocket.send_json({"input": sample})
    except WebSocketDisconnect:
        pass
    except (OSError, RuntimeError):
        # Client may have disconnected while a frame was being written.
        pass
    finally:
        if disconnect_task is not None:
            disconnect_task.cancel()
        # Send the signal before awaiting anything: a WebSocket task can be
        # cancelled as soon as the browser leaves. Kill the entire process group
        # so the bridge cannot outlive its monitor.
        if process is not None and process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        try:
            if process is not None:
                try:
                    await asyncio.wait_for(process.wait(), timeout=4.0)
                except TimeoutError:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await process.wait()
        finally:
            _monitor_lock.release()
        try:
            await websocket.close()
        except (RuntimeError, WebSocketDisconnect):
            pass
