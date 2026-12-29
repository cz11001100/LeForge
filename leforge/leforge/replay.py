# Copyright 2025 The HuggingFace Inc. team. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Dataset action replay through the same hardware/simulation Robot backends."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from .robot_factory import (
    ROBOT_BACKEND_HARDWARE,
    ROBOT_BACKEND_SIM,
    normalize_robot_backend,
    robot_cli_args,
)
from .utils.config import setup_follower_calibration_file

logger = logging.getLogger(__name__)

_PREVIEW_DIR = Path.home() / ".cache" / "huggingface" / "lerobot" / "inference_preview"
_STATE_LOCK = threading.Lock()


class ReplayRequest(BaseModel):
    repo_id: str
    episode: int = 0
    backend: Literal["hardware", "sim", "ms6mt"] = ROBOT_BACKEND_SIM
    robot_model: Literal["so101"] = "so101"  # Legacy API serves only SO-101.
    follower_port: str = ""
    follower_config: str = ""
    sim_env: str = ""
    sim_task_id: int | None = None
    sim_task: str = ""
    root: str = ""
    fps: int = 0


replay_active = False
_replay_proc: subprocess.Popen | None = None
_replay_meta: dict[str, Any] = {}
_replay_log_path: Path | None = None


def _pump_stdout(proc: subprocess.Popen, log_handle) -> None:
    try:
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            log_handle.write(raw.decode("utf-8", errors="replace"))
            log_handle.flush()
    except Exception:
        logger.exception("Replay stdout pump failed")
    finally:
        log_handle.close()


def handle_start_replay(request: ReplayRequest) -> dict[str, Any]:
    global replay_active, _replay_proc, _replay_meta, _replay_log_path

    from . import record as _record, rollout as _rollout, teleoperate as _teleoperate

    backend = normalize_robot_backend(request.backend)
    if backend == "ms6mt":
        return {"success": False, "status_code": 400, "message": "MS6MT 请使用 原生机器人配置页，禁止通过 SO-101 工作流发送动作。"}
    if not request.repo_id:
        return {"success": False, "status_code": 400, "message": "A dataset repo_id is required"}
    if request.episode < 0:
        return {"success": False, "status_code": 400, "message": "Episode must be non-negative"}
    if backend == ROBOT_BACKEND_HARDWARE and (not request.follower_port or not request.follower_config):
        return {"success": False, "status_code": 400, "message": "Hardware replay requires a follower port and calibration"}

    with _STATE_LOCK:
        if replay_active:
            return {"success": False, "status_code": 409, "message": "Replay is already active"}
        if _teleoperate.teleoperation_active or _record.recording_active or _rollout.inference_active:
            return {"success": False, "status_code": 409, "message": "Stop teleoperation, recording or inference before replay"}
        replay_active = True

    log_handle = None
    try:
        follower_id = (
            setup_follower_calibration_file(request.follower_config)
            if backend == ROBOT_BACKEND_HARDWARE
            else ""
        )
        cmd = [
            sys.executable,
            "-m",
            "leforge.replay_runtime",
            *robot_cli_args(
                backend=backend,
                follower_port=request.follower_port,
                follower_config_name=follower_id,
                sim_env=request.sim_env,
                sim_task_id=request.sim_task_id,
                sim_task=request.sim_task,
            ),
            f"--dataset.repo_id={request.repo_id}",
            f"--dataset.episode={request.episode}",
            "--play_sounds=false",
        ]
        if request.root:
            cmd.append(f"--dataset.root={request.root}")
        if request.fps > 0:
            cmd.append(f"--dataset.fps={request.fps}")

        log_dir = Path.home() / ".cache" / "huggingface" / "lerobot" / "replay_logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{int(time.time())}.log"
        log_handle = log_path.open("w", buffering=1)
        _PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        for stale in _PREVIEW_DIR.glob("*.jpg"):
            stale.unlink(missing_ok=True)

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        threading.Thread(
            target=_pump_stdout,
            args=(proc, log_handle),
            name="replay-stdout-pump",
            daemon=True,
        ).start()
        log_handle = None
    except Exception as exc:
        if log_handle is not None:
            log_handle.close()
        replay_active = False
        logger.exception("Failed to start replay")
        return {"success": False, "status_code": 500, "message": f"Failed to start replay: {exc}"}

    with _STATE_LOCK:
        _replay_proc = proc
        _replay_log_path = log_path
        _replay_meta = {
            "repo_id": request.repo_id,
            "episode": request.episode,
            "backend": backend,
            "started_at": time.time(),
            "log_path": str(log_path),
            "cameras": ["up", "side", "wrist"] if backend == ROBOT_BACKEND_SIM else [],
        }
    return {"success": True, "message": "Replay started", "log_path": str(log_path)}


def handle_stop_replay() -> dict[str, Any]:
    global replay_active, _replay_proc, _replay_meta, _replay_log_path

    with _STATE_LOCK:
        if not replay_active or _replay_proc is None:
            return {"success": False, "status_code": 409, "message": "No replay is active"}
        proc = _replay_proc
    try:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    finally:
        with _STATE_LOCK:
            replay_active = False
            _replay_proc = None
            _replay_meta = {}
            _replay_log_path = None
    return {"success": True, "message": "Replay stopped"}


def handle_replay_status() -> dict[str, Any]:
    global replay_active, _replay_proc, _replay_meta

    with _STATE_LOCK:
        proc = _replay_proc
        if proc is not None and proc.poll() is not None:
            rc = proc.returncode
            meta = dict(_replay_meta)
            replay_active = False
            _replay_proc = None
            _replay_meta = {}
            return {
                "replay_active": False,
                "exited": True,
                "exit_code": rc,
                "repo_id": meta.get("repo_id"),
                "episode": meta.get("episode"),
                "backend": meta.get("backend"),
                "camera_names": meta.get("cameras", []),
                "log_path": meta.get("log_path"),
            }
        return {
            "replay_active": replay_active,
            "exited": False,
            "repo_id": _replay_meta.get("repo_id"),
            "episode": _replay_meta.get("episode"),
            "backend": _replay_meta.get("backend"),
            "camera_names": _replay_meta.get("cameras", []),
            "log_path": _replay_meta.get("log_path"),
            "elapsed_s": time.time() - _replay_meta.get("started_at", time.time()),
        }


def replay_camera_feed_frames(cam_key: str, fps: float = 5.0):
    """Serve the latest SimRobot replay frame as multipart MJPEG."""
    interval = 1.0 / fps
    preview_file = _PREVIEW_DIR / f"{cam_key}.jpg"
    last_frame: bytes | None = None
    while replay_active:
        try:
            if preview_file.exists():
                last_frame = preview_file.read_bytes()
        except OSError:
            pass
        if last_frame is not None:
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + last_frame + b"\r\n"
        time.sleep(interval)
