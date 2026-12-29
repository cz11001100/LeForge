"""PICO calibration monitor tests without a headset or robot."""
from __future__ import annotations

from pathlib import Path
import time
import os

from fastapi import FastAPI
from fastapi.testclient import TestClient

from leforge.pico_input import router, _monitor_lock
from leforge.utils import config


def test_robot_teleop_type_persists_without_overwriting_ports(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROBOTS_PATH", str(tmp_path))
    assert config.save_robot_record("arm", {"leader_port": "/dev/ttyUSB0", "teleop_type": "pico"})
    record = config.get_robot_record("arm")
    assert record["teleop_type"] == "pico"
    assert record["leader_port"] == "/dev/ttyUSB0"
    assert config.save_robot_record("arm", {"follower_port": "/dev/ttyUSB1"})
    assert config.get_robot_record("arm")["teleop_type"] == "pico"


def test_missing_pico_project_reports_error(tmp_path, monkeypatch):
    monkeypatch.setenv("LEFORGE_PICO_ROOT", str(tmp_path))
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client, client.websocket_connect('/ws/pico-input') as ws:
        assert "未找到" in ws.receive_json()["error"]


def test_websocket_stream_and_subprocess_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("LEFORGE_PICO_ROOT", str(tmp_path))
    monitor = tmp_path / "scripts/linux/inspect_input.py"
    monitor.parent.mkdir(parents=True)
    bridge = tmp_path / "runtime/pico-linux/bin/pico_controller_bridge"
    bridge.parent.mkdir(parents=True)
    bridge.touch()
    marker = tmp_path / "pid"
    monitor.write_text(
        'import json, os, time\n'
        f'open({str(marker)!r}, "w").write(str(os.getpid()))\n'
        'while True:\n'
        ' print(json.dumps({"left": None, "right": None}), flush=True)\n'
        ' time.sleep(.05)\n'
    )
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        with client.websocket_connect('/ws/pico-input') as ws:
            assert ws.receive_json() == {"input": {"left": None, "right": None}}
        # Disconnect is noticed on the next output; wait for process teardown.
        deadline = time.monotonic() + 2
        while _monitor_lock.locked() and time.monotonic() < deadline:
            time.sleep(.01)
        assert not _monitor_lock.locked()
        pid = int(marker.read_text())
        deadline = time.monotonic() + 2
        while True:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            if time.monotonic() >= deadline:
                raise AssertionError("PICO monitor process was left running")
            time.sleep(.01)
        with client.websocket_connect('/ws/pico-input') as ws:
            assert ws.receive_json()["input"]["right"] is None


def test_robot_type_api_validation(client, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROBOTS_PATH", str(tmp_path))
    response = client.post('/robots/arm?create=true', json={"teleop_type": "pico", "leader_port": "/dev/ttyUSB0"})
    assert response.status_code == 200
    assert response.json()["robot"]["teleop_type"] == "pico"
    response = client.post('/robots/arm', json={"teleop_type": "invalid"})
    assert response.status_code == 400
    record = client.get('/robots/arm').json()["robot"]
    assert record["teleop_type"] == "pico"
    assert record["leader_port"] == "/dev/ttyUSB0"
