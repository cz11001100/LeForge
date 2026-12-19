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

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _reset_replay_globals(monkeypatch: pytest.MonkeyPatch) -> None:
    from leforge import replay

    monkeypatch.setattr(replay, "replay_active", False)
    monkeypatch.setattr(replay, "_replay_proc", None)
    monkeypatch.setattr(replay, "_replay_meta", {})
    monkeypatch.setattr(replay, "_replay_log_path", None)


def test_replay_request_defaults_to_simulation() -> None:
    from leforge.replay import ReplayRequest

    request = ReplayRequest(repo_id="local/dataset", episode=0)
    assert request.backend == "sim"
    assert request.follower_port == ""
    assert request.follower_config == ""


def test_start_simulation_replay_builds_envhub_command(monkeypatch, tmp_path) -> None:
    from leforge import replay

    captured: dict = {}

    class _Proc:
        pid = 1234
        stdout = None

        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

    def fake_popen(cmd, **kwargs):
        captured["cmd"] = cmd
        return _Proc()

    class _Thread:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            pass

    monkeypatch.setattr(replay.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(replay.threading, "Thread", _Thread)
    monkeypatch.setattr(
        replay,
        "setup_follower_calibration_file",
        lambda cfg: (_ for _ in ()).throw(AssertionError("sim must not require follower calibration")),
    )

    result = replay.handle_start_replay(
        replay.ReplayRequest(
            repo_id="local/dataset",
            episode=2,
            backend="sim",
            sim_task="grasp the red ball",
        )
    )

    assert result["success"] is True
    cmd = captured["cmd"]
    assert "leforge.replay_runtime" in cmd
    assert "--robot.type=sim" in cmd
    assert "--robot.env.type=envhub" in cmd
    assert "--dataset.repo_id=local/dataset" in cmd
    assert "--dataset.episode=2" in cmd
    assert not any(arg.startswith("--robot.port=") for arg in cmd)


def test_replay_status_idle_and_stop_idle() -> None:
    from leforge.replay import handle_replay_status, handle_stop_replay

    status = handle_replay_status()
    assert status["replay_active"] is False
    assert status["exited"] is False
    assert handle_stop_replay()["status_code"] == 409
