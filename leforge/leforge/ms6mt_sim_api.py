"""The simulation transport serves only static meshes and per-socket MuJoCo state."""
import asyncio
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from .ms6mt_sim import Table

router = APIRouter()
MESHES = {"base_link", "pgia_140_80", "pgia_fingertip"} | {f"J{i}_Link" for i in range(1,7)}


@router.get("/simulation/ms6mt/mesh/{part}")
def mesh(part: str):
    if part not in MESHES:
        raise HTTPException(404)
    return FileResponse(Path(__file__).with_name("ms6mt_assets") / f"{part}.stl.gz",
                        media_type="model/stl", headers={"Content-Encoding":"gzip","Cache-Control":"private, max-age=86400"})


@router.websocket("/ws/simulation/ms6mt")
async def simulation(ws: WebSocket):
    host = ws.headers.get("host","")
    local = {"127.0.0.1","localhost","::1"}
    if (not ws.client or ws.client.host not in local or host.split(":")[0] not in local
            or ws.headers.get("origin") != "http://"+host):
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        sim = await run_in_threadpool(Table)
        await ws.send_json(sim.frame())
        clock = time.monotonic()
        while True:
            msg = await asyncio.wait_for(ws.receive_json(),120)
            if not isinstance(msg,dict) or not isinstance(msg.get("op"),str):
                raise ValueError("仿真命令无效。")
            dt = time.monotonic()-clock
            if dt < .03:
                await asyncio.sleep(.03-dt)
            now = time.monotonic()
            ticks = min(50, int((now-clock)/.002))
            clock = now if ticks==50 else clock+ticks*.002
            if msg["op"]!="tick":
                sim.command(msg)
            sim.step(ticks)
            await ws.send_json(sim.frame())
    except WebSocketDisconnect:
        return
    except Exception as exc:
        try:
            await ws.send_json({"error":str(exc)[:200] or "仿真会话已结束"})
            await ws.close()
        except (RuntimeError,WebSocketDisconnect):
            pass
