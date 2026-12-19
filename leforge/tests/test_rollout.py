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
"""Tests for leforge.rollout — request schema, pure helpers, and the
non-subprocess branches of the start/stop/status handlers.

handle_start_inference's happy path spawns a real subprocess and a stdout-
pumping thread; covering it would require mocking subprocess.Popen, threading,
and setup_follower_calibration_file. We test only the early-return mutex
branches here — the parts that matter for safety."""

from __future__ import annotations

import io
import json

import pytest


@pytest.fixture(autouse=True)
def _reset_rollout_globals(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reset rollout's module-level state around each test so a leaking
    `inference_active=True` from one case can't poison the next."""
    from leforge import rollout

    monkeypatch.setattr(rollout, "inference_active", False)
    monkeypatch.setattr(rollout, "_inference_proc", None)
    monkeypatch.setattr(rollout, "_inference_started_at", None)
    monkeypatch.setattr(rollout, "_inference_rollout_started_at", None)
    monkeypatch.setattr(rollout, "_inference_meta", {})
    monkeypatch.setattr(rollout, "_inference_remaining_runs", 0)
    monkeypatch.setattr(rollout, "_inference_current_run", 0)
    monkeypatch.setattr(rollout, "_inference_restart_config", {})
    monkeypatch.setattr(rollout, "_inference_setup_retries", 0)
    monkeypatch.setattr(rollout, "_inference_start_cancel", False)
    monkeypatch.setattr(rollout, "_inference_last_exit_at", 0.0)


def test_inference_request_rejects_missing_required_fields() -> None:
    from pydantic import ValidationError

    from leforge.rollout import InferenceRequest

    with pytest.raises(ValidationError):
        InferenceRequest()


def test_inference_request_has_expected_defaults() -> None:
    from leforge.rollout import InferenceRequest

    req = InferenceRequest(
        follower_port="/dev/ttyUSB0",
        follower_config="robot_a",
        policy_ref="user/repo@checkpoints/000050",
    )
    assert req.task == ""
    assert req.cameras == {}
    assert req.duration_s == 60


def test_inference_request_supports_sim_without_follower_calibration() -> None:
    from leforge.rollout import InferenceRequest

    req = InferenceRequest(
        backend="sim",
        policy_ref="user/repo@checkpoints/000050",
        sim_task="grasp the blue ball",
        sim_seed=1000,
    )
    assert req.backend == "sim"
    assert req.follower_port == ""
    assert req.follower_config == ""
    assert req.sim_task == "grasp the blue ball"
    assert req.sim_seed == 1000


def test_handle_start_simulation_inference_builds_sim_robot_command(monkeypatch, tmp_path) -> None:
    from leforge import rollout

    captured: dict = {}

    class _Proc:
        pid = 4321
        stdin = io.BytesIO()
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

    monkeypatch.setattr(rollout, "_resolve_policy_path", lambda ref: str(tmp_path / "model"))
    monkeypatch.setattr(rollout, "_detect_device", lambda: "cpu")
    monkeypatch.setattr(rollout, "_hf_offline_env", lambda path: {})
    monkeypatch.setattr(rollout.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(rollout.threading, "Thread", _Thread)
    monkeypatch.setattr(
        rollout,
        "setup_follower_calibration_file",
        lambda cfg: (_ for _ in ()).throw(AssertionError("sim must not require follower calibration")),
    )

    request = rollout.InferenceRequest(
        backend="sim",
        policy_ref="user/repo@checkpoints/000050",
        task="grasp the blue ball",
        sim_task="grasp the blue ball",
        sim_seed=1000,
        duration_s=2,
    )
    result = rollout.handle_start_inference(request)

    assert result["success"] is True
    cmd = captured["cmd"]
    assert "--robot.type=sim" in cmd
    assert "--robot.env.type=envhub" in cmd
    assert "--leforge.sim_seed=1000" in cmd
    assert "--task=grasp the blue ball" in cmd
    assert not any(arg.startswith("--robot.port=") for arg in cmd)
    assert "--robot.id=leforge_sim" in cmd


def test_switch_simulation_scene_restarts_with_matching_policy_prompt(monkeypatch) -> None:
    from leforge import rollout

    monkeypatch.setattr(rollout, "inference_active", True)
    monkeypatch.setattr(rollout, "_inference_proc", object())
    monkeypatch.setattr(rollout, "_inference_meta", {"backend": "sim"})
    monkeypatch.setattr(
        rollout,
        "_inference_restart_config",
        {"backend": "sim", "policy_ref": "local/model", "n_runs": 2, "task": "grasp the red ball"},
    )
    monkeypatch.setattr(rollout, "handle_stop_inference", lambda: {"success": True})
    captured: dict = {}

    def fake_start(request):
        captured.update(request.model_dump())
        return {"success": True, "message": "started"}

    monkeypatch.setattr(rollout, "handle_start_inference", fake_start)

    result = rollout.handle_switch_inference_scene(
        rollout.InferenceSceneRequest(task="grasp the blue ball", seed=1000)
    )

    assert result["success"] is True
    assert result["restarted"] is True
    assert captured["task"] == "grasp the blue ball"
    assert captured["sim_task"] == "grasp the blue ball"
    assert captured["sim_seed"] == 1000
    assert captured["n_runs"] == 2


def test_sim_reset_trigger_resets_robot_and_planner(monkeypatch, tmp_path) -> None:
    from types import SimpleNamespace

    from leforge import smooth_rollout

    calls: list[tuple[int | None, bool, bool]] = []

    class _Inner:
        def start_episode(self, seed=None):
            calls.append((seed, False, False))

    class _Wrapper:
        inner = _Inner()

        def start_episode(self, seed=None):
            self.inner.start_episode(seed=seed)

        def get_observation(self):
            return {"shoulder_pan.pos": 1.0}

    class _Engine:
        def reset(self):
            calls.append((None, True, False))

    class _Interpolator:
        def reset(self):
            calls.append((None, False, True))

    strategy = SimpleNamespace(_engine=_Engine(), _interpolator=_Interpolator(), _cached_obs_processed=object())
    ctx = SimpleNamespace(hardware=SimpleNamespace(robot_wrapper=_Wrapper(), initial_position=None))
    monkeypatch.setattr(smooth_rollout, "_PREVIEW_DIR", tmp_path)
    (tmp_path / smooth_rollout._RESET_FILE).write_text(json.dumps({"seed": 1000}))

    smooth_rollout._consume_sim_reset(ctx, strategy)

    assert (1000, False, False) in calls
    assert (None, True, False) in calls
    assert (None, False, True) in calls
    assert not (tmp_path / smooth_rollout._RESET_FILE).exists()
    assert ctx.hardware.initial_position == {"shoulder_pan.pos": 1.0}


def test_detect_device_returns_cpu_when_neither_cuda_nor_mps(monkeypatch: pytest.MonkeyPatch) -> None:
    import torch

    from leforge.rollout import _detect_device

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: False)
    assert _detect_device() == "cpu"


def test_detect_device_prefers_cuda_over_mps(monkeypatch: pytest.MonkeyPatch) -> None:
    import torch

    from leforge.rollout import _detect_device

    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: True)
    assert _detect_device() == "cuda"


def test_detect_device_falls_back_to_mps_when_no_cuda(monkeypatch: pytest.MonkeyPatch) -> None:
    import torch

    from leforge.rollout import _detect_device

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: True)
    assert _detect_device() == "mps"


def test_detect_device_returns_cpu_when_torch_probe_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """The function wraps both probes in a broad try/except — if torch is
    broken at runtime we still need a sensible fallback."""
    import torch

    from leforge.rollout import _detect_device

    def _boom() -> bool:
        raise RuntimeError("simulated torch.cuda failure")

    monkeypatch.setattr(torch.cuda, "is_available", _boom)
    assert _detect_device() == "cpu"


def test_resolve_policy_path_returns_local_dir_unchanged(tmp_path) -> None:
    from leforge.rollout import _resolve_policy_path

    pretrained = tmp_path / "pretrained_model"
    pretrained.mkdir()
    assert _resolve_policy_path(str(pretrained)) == str(pretrained)


def test_resolve_policy_path_raises_on_unparsable_ref() -> None:
    from leforge.rollout import _resolve_policy_path

    with pytest.raises(ValueError, match="Unrecognised policy ref"):
        _resolve_policy_path("not-a-real-ref-no-at-sign")


def test_resolve_policy_path_resolves_hub_ref(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """Hub refs ('user/repo@checkpoints/000050') must be passed through
    snapshot_download and joined to the standard checkpoints/<step>/pretrained_model
    layout."""
    from leforge.rollout import _resolve_policy_path

    fake_root = tmp_path / "snapshot"
    fake_root.mkdir()
    seen_kwargs: dict = {}

    def fake_snapshot_download(**kwargs):
        seen_kwargs.update(kwargs)
        return str(fake_root)

    monkeypatch.setattr("huggingface_hub.snapshot_download", fake_snapshot_download)

    result = _resolve_policy_path("user/my-repo@checkpoints/000050")

    assert seen_kwargs["repo_id"] == "user/my-repo"
    assert seen_kwargs["repo_type"] == "model"
    assert seen_kwargs["allow_patterns"] == ["checkpoints/000050/pretrained_model/*"]
    assert result == str(fake_root / "checkpoints" / "000050" / "pretrained_model")


def test_resolve_policy_path_resolves_hub_root_ref(monkeypatch, tmp_path) -> None:
    """A flat-model ref ('user/repo@root') downloads the whole repo and
    returns its root."""
    from leforge.rollout import _resolve_policy_path

    fake_root = tmp_path / "snapshot"
    fake_root.mkdir()
    seen = {}

    def fake_snapshot_download(**kwargs):
        seen.update(kwargs)
        return str(fake_root)

    monkeypatch.setattr("huggingface_hub.snapshot_download", fake_snapshot_download)
    result = _resolve_policy_path("user/repo@root")
    assert seen["repo_id"] == "user/repo"
    assert "allow_patterns" not in seen
    assert result == str(fake_root)


def test_format_cameras_arg_empty_yields_empty_braces() -> None:
    from leforge.rollout import _format_cameras_arg

    assert _format_cameras_arg({}) == "{}"


def test_format_cameras_arg_renames_camera_index_to_index_or_path() -> None:
    """lerobot's CLI expects `index_or_path`, but the frontend posts
    `camera_index`. The rename is the whole point of this helper."""
    from leforge.rollout import _format_cameras_arg

    result = _format_cameras_arg(
        {"front": {"type": "opencv", "camera_index": 0, "width": 640, "height": 480, "fps": 30}}
    )
    assert "index_or_path: 0" in result
    assert "camera_index" not in result
    assert result.startswith("{front: {")
    assert result.endswith("}}")


def test_format_cameras_arg_omits_none_values() -> None:
    from leforge.rollout import _format_cameras_arg

    result = _format_cameras_arg({"front": {"camera_index": 0, "fps": None}})
    assert "fps" not in result
    assert "index_or_path: 0" in result


def test_format_cameras_arg_handles_multiple_cameras() -> None:
    from leforge.rollout import _format_cameras_arg

    result = _format_cameras_arg(
        {
            "front": {"camera_index": 0, "fps": 30},
            "wrist": {"camera_index": 1, "fps": 30},
        }
    )
    assert "front: {" in result
    assert "wrist: {" in result


def test_handle_stop_inference_when_idle_returns_409() -> None:
    from leforge.rollout import handle_stop_inference

    result = handle_stop_inference()
    assert result["success"] is False
    assert result["status_code"] == 409


def test_handle_inference_status_when_idle_returns_dict_with_expected_keys() -> None:
    from leforge.rollout import handle_inference_status

    result = handle_inference_status()
    assert isinstance(result, dict)
    assert result["inference_active"] is False
    for key in ("started_at", "rollout_started_at", "elapsed_s", "rollout_elapsed_s"):
        assert key in result


def _stub_request():
    from leforge.rollout import InferenceRequest

    return InferenceRequest(
        follower_port="/dev/ttyUSB0",
        follower_config="robot_a",
        policy_ref="user/repo@checkpoints/000050",
    )


def test_handle_start_inference_blocked_when_teleoperation_active(monkeypatch) -> None:
    """If teleop owns the bus, inference must refuse rather than race for
    the serial port."""
    from leforge.rollout import handle_start_inference

    monkeypatch.setattr("leforge.teleoperate.teleoperation_active", True)
    result = handle_start_inference(_stub_request())
    assert result["success"] is False
    assert result["status_code"] == 409
    assert "Teleoperation" in result["message"]


def test_handle_start_inference_blocked_when_recording_active(monkeypatch) -> None:
    from leforge.rollout import handle_start_inference

    monkeypatch.setattr("leforge.record.recording_active", True)
    result = handle_start_inference(_stub_request())
    assert result["success"] is False
    assert result["status_code"] == 409
    assert "Recording" in result["message"]


def test_handle_start_inference_blocked_when_replay_active(monkeypatch) -> None:
    from leforge.rollout import handle_start_inference

    monkeypatch.setattr("leforge.replay.replay_active", True)
    result = handle_start_inference(_stub_request())
    assert result["success"] is False
    assert result["status_code"] == 409
    assert "replay" in result["message"].lower()


def test_handle_start_inference_blocked_when_already_active(monkeypatch) -> None:
    from leforge import rollout

    monkeypatch.setattr(rollout, "inference_active", True)
    result = rollout.handle_start_inference(_stub_request())
    assert result["success"] is False
    assert result["status_code"] == 409
    assert "already active" in result["message"]


def test_handle_start_inference_closes_log_when_popen_fails(monkeypatch, tmp_path) -> None:
    """If Popen fails after the log file is opened, the handle must be closed,
    not leaked — on Windows a leaked handle also keeps the log file locked."""
    from leforge import rollout

    monkeypatch.setattr(rollout, "setup_follower_calibration_file", lambda cfg: "robot_a")
    monkeypatch.setattr(rollout, "_resolve_policy_path", lambda ref: str(tmp_path / "model"))

    opened: list = []
    real_open = rollout.Path.open

    def tracking_open(self, *args, **kwargs):
        handle = real_open(self, *args, **kwargs)
        opened.append(handle)
        return handle

    monkeypatch.setattr(rollout.Path, "open", tracking_open)

    def boom(*args, **kwargs):
        raise OSError("simulated Popen failure")

    monkeypatch.setattr(rollout.subprocess, "Popen", boom)

    result = rollout.handle_start_inference(_stub_request())

    assert result["success"] is False
    assert result["status_code"] == 500
    assert opened, "expected the inference log file to have been opened"
    assert all(handle.closed for handle in opened), "log handle leaked on Popen failure"
    assert rollout.inference_active is False


def test_stop_during_startup_cancels_before_popen(monkeypatch, tmp_path) -> None:
    """A stop in the claim→Popen window must not leave an unstoppable child."""
    from leforge import rollout

    popen_calls: list = []

    def stop_from_setup(cfg):
        stopped = rollout.handle_stop_inference()
        assert stopped["success"] is True
        return "robot_a"

    monkeypatch.setattr(rollout, "setup_follower_calibration_file", stop_from_setup)
    monkeypatch.setattr(rollout, "_resolve_policy_path", lambda ref: str(tmp_path / "model"))
    monkeypatch.setattr(rollout.subprocess, "Popen", lambda *a, **kw: popen_calls.append((a, kw)))

    result = rollout.handle_start_inference(_stub_request())

    assert result["success"] is False
    assert result["status_code"] == 409
    assert "cancel" in result["message"].lower()
    assert popen_calls == [], "Popen must not run after a stop request"
    assert rollout.inference_active is False
    assert rollout._inference_start_cancel is False


def test_status_reports_starting_window(monkeypatch) -> None:
    from leforge import rollout

    monkeypatch.setattr(rollout, "inference_active", True)
    monkeypatch.setattr(rollout, "_inference_proc", None)
    assert rollout.handle_inference_status()["starting"] is True


def test_pid_alive_on_windows_does_not_signal_process(monkeypatch) -> None:
    import os
    import types

    from leforge.rollout_eval import _pid_alive

    killed: list = []

    def forbidden_kill(*args, **kwargs):
        killed.append(args)
        raise AssertionError("os.kill must not be used as a Windows liveness probe")

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(os, "kill", forbidden_kill)
    monkeypatch.setitem(
        __import__("sys").modules,
        "psutil",
        types.SimpleNamespace(pid_exists=lambda pid: pid == 4242),
    )
    assert _pid_alive(4242) is True
    assert _pid_alive(999) is False
    assert killed == []


def test_classify_outcome_ok_warns_and_fails() -> None:
    from leforge.rollout import _classify_outcome

    # rc 0/None => the run was fine.
    assert _classify_outcome(0, True, "overload") == "ok"
    assert _classify_outcome(None, True, None) == "ok"
    # Non-zero AFTER the rollout started, with a torque-disable/overload on
    # shutdown => the skill ran; only cleanup tripped.
    assert _classify_outcome(1, True, "Motor 6 overload, torque_enable failed") == "ran_with_warning"
    # Never started, or an unrelated error => a real failure.
    assert _classify_outcome(1, False, "overload") == "failed"
    assert _classify_outcome(1, True, "could not connect to the arm") == "failed"
    # A connection lost mid-run (cable bumped while the policy is driving)
    # is a real failure, not a shutdown/cleanup warning.
    assert _classify_outcome(1, True, "DeviceNotConnectedError: follower is not connected") == "failed"


def _write_policy_config(tmp_path, config: dict) -> str:
    policy_dir = tmp_path / "pretrained_model"
    policy_dir.mkdir()
    (policy_dir / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return str(policy_dir)


def test_hf_offline_env_pins_subprocess_when_base_is_cached(tmp_path, monkeypatch) -> None:
    """The hub HEAD-probes transformers makes while building the SmolVLM
    processor cost ~22s of a ~50s setup, so a cached base must go offline."""
    from leforge.rollout import _hf_offline_env

    seen: list[dict] = []

    def fake_snapshot_download(**kwargs):
        seen.append(kwargs)
        return str(tmp_path / "snapshot")

    monkeypatch.setattr("huggingface_hub.snapshot_download", fake_snapshot_download)

    path = _write_policy_config(tmp_path, {"type": "smolvla", "vlm_model_name": "HuggingFaceTB/SmolVLM2-500M-Video-Instruct"})

    assert _hf_offline_env(path) == {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    assert seen == [{"repo_id": "HuggingFaceTB/SmolVLM2-500M-Video-Instruct", "local_files_only": True}]


def test_hf_offline_env_stays_online_when_base_missing(tmp_path, monkeypatch) -> None:
    from leforge.rollout import _hf_offline_env

    def uncached(**kwargs):
        raise OSError("no cached files")

    monkeypatch.setattr("huggingface_hub.snapshot_download", uncached)

    path = _write_policy_config(tmp_path, {"type": "smolvla", "vlm_model_name": "someone/NotCached"})

    assert _hf_offline_env(path) == {}


def test_hf_offline_env_allows_policies_without_hub_refs(tmp_path) -> None:
    from leforge.rollout import _hf_offline_env

    path = _write_policy_config(tmp_path, {"type": "diffusion", "device": "cuda", "n_action_steps": 16})

    assert _hf_offline_env(path) == {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}


def test_rollout_inference_args_uses_rtc_for_relative_action_policies(tmp_path) -> None:
    from leforge.rollout import _rollout_inference_args

    policy_dir = tmp_path / "pretrained_model"
    policy_dir.mkdir()
    (policy_dir / "config.json").write_text(
        json.dumps({"type": "groot", "use_relative_actions": True, "n_action_steps": 16}),
        encoding="utf-8",
    )
    assert _rollout_inference_args(str(policy_dir)) == [
        "--inference.type=rtc",
        "--inference.rtc.execution_horizon=16",
        "--inference.queue_threshold=0",
    ]


def test_rollout_inference_args_omits_rtc_for_absolute_policies(tmp_path) -> None:
    from leforge.rollout import _rollout_inference_args

    policy_dir = tmp_path / "pretrained_model"
    policy_dir.mkdir()
    (policy_dir / "config.json").write_text(
        json.dumps({"type": "act", "use_relative_actions": False}),
        encoding="utf-8",
    )
    assert _rollout_inference_args(str(policy_dir)) == []


def test_rollout_inference_args_uses_groot_chunk_default_when_missing(tmp_path) -> None:
    from leforge.rollout import _rollout_inference_args

    policy_dir = tmp_path / "pretrained_model"
    policy_dir.mkdir()
    (policy_dir / "config.json").write_text(
        json.dumps({"type": "groot", "use_relative_actions": True}),
        encoding="utf-8",
    )
    assert _rollout_inference_args(str(policy_dir)) == [
        "--inference.type=rtc",
        "--inference.rtc.execution_horizon=16",
        "--inference.queue_threshold=0",
    ]


def test_friendly_hint_maps_common_failures() -> None:
    from leforge.rollout import _friendly_hint

    assert "gripper" in (_friendly_hint("Motor overload detected") or "").lower()
    assert "connect" in (_friendly_hint("Failed to connect to the follower") or "").lower()
    assert (
        "rtc"
        in (
            _friendly_hint("GrootPolicy.select_action does not support relative-action policies") or ""
        ).lower()
    )
    assert _friendly_hint("some unrecognised traceback") is None
    assert _friendly_hint(None) is None


def test_extract_error_from_log_pulls_exception_tail(tmp_path) -> None:
    from leforge.rollout import _extract_error_from_log

    log = tmp_path / "rollout.log"
    log.write_text(
        "INFO starting rollout\n"
        "Traceback (most recent call last):\n"
        '  File "x.py", line 1\n'
        "RuntimeError: gripper overload during shutdown\n",
        encoding="utf-8",
    )
    out = _extract_error_from_log(str(log))
    assert out is not None and "RuntimeError: gripper overload during shutdown" in out
    assert _extract_error_from_log(None) is None
    assert _extract_error_from_log(str(tmp_path / "missing.log")) is None


def test_format_cameras_arg_keeps_v4l2_controls_out_of_lerobot_config() -> None:
    from leforge.rollout import _format_cameras_arg

    result = _format_cameras_arg(
        {"wrist": {"camera_index": 6, "exposure": 10, "gain": 32, "fps": 30}}
    )
    assert "exposure" not in result
    assert "gain" not in result
    assert "index_or_path: 6" in result


def test_apply_v4l2_camera_controls_registers_manual_controls(monkeypatch) -> None:
    from leforge import rollout, v4l2

    seen = {}
    monkeypatch.setattr(
        v4l2, "configure_manual_controls", lambda cams: seen.update(configure=cams)
    )
    applied = []
    monkeypatch.setattr(
        v4l2, "apply_camera_controls", lambda path, label="": applied.append((path, label))
    )
    cameras = {"wrist": {"camera_index": 6, "exposure": 10}}
    rollout._apply_v4l2_camera_controls(cameras)
    assert seen["configure"] == cameras
    assert applied == [("/dev/video6", "wrist")]


# ---------------------------------------------------------------------------
# Remote inference (LeRobot 0.7 Zenoh)
# ---------------------------------------------------------------------------


def test_remote_inference_args_builds_zenoh_flags() -> None:
    from leforge.rollout import _remote_inference_args

    args = _remote_inference_args(
        endpoint="tcp/192.168.1.50:7447",
        deployment="leforge_act",
        semantics="leforge_so100_act_v1",
        mode="rtc_guided",
        zenoh_config_path="/path/to/zenoh.json5",
    )
    args_set = set(args)
    assert "--inference.type=remote" in args_set
    assert "--inference.endpoint=tcp/192.168.1.50:7447" in args_set
    assert "--inference.deployment=leforge_act" in args_set
    assert "--inference.semantics=leforge_so100_act_v1" in args_set
    assert "--inference.mode=rtc_guided" in args_set
    assert "--inference.zenoh_config_path=/path/to/zenoh.json5" in args_set
    # Remote mode must never carry local policy config.
    assert not any(a.startswith("--policy") or a.startswith("--device") for a in args)


def test_remote_inference_args_requires_deployment_and_semantics() -> None:
    from leforge.rollout import _remote_inference_args

    with pytest.raises(ValueError):
        _remote_inference_args("tcp/127.0.0.1:7447", "", "semantics")
    with pytest.raises(ValueError):
        _remote_inference_args("tcp/127.0.0.1:7447", "deployment", "")


def test_remote_inference_args_rejects_unknown_mode() -> None:
    from leforge.rollout import _remote_inference_args

    with pytest.raises(ValueError):
        _remote_inference_args("tcp/127.0.0.1:7447", "d", "s", mode="bogus")


def test_remote_inference_args_omits_optional_zenoh_config_when_empty() -> None:
    from leforge.rollout import _remote_inference_args

    args = _remote_inference_args("tcp/127.0.0.1:7447", "d", "s")
    assert not any("zenoh_config_path" in a for a in args)


def test_remote_request_defaults() -> None:
    from leforge.rollout import InferenceRequest

    req = InferenceRequest(
        follower_port="/dev/ttyUSB0",
        follower_config="robot_a",
        policy_ref="user/repo@checkpoints/000050",
    )
    assert req.remote_enabled is False
    assert req.remote_endpoint == "tcp/127.0.0.1:7447"
    assert req.remote_mode == "chunk"


def test_remote_status_fields() -> None:
    from leforge.rollout import _smoothing_status_fields

    fields = _smoothing_status_fields({
        "remote_enabled": True,
        "remote_endpoint": "tcp/192.168.1.50:7447",
        "remote_deployment": "leforge_act",
        "remote_mode": "chunk",
    })
    assert fields["remote_enabled"] is True
    assert fields["remote_deployment"] == "leforge_act"
    assert fields["remote_endpoint"] == "tcp/192.168.1.50:7447"
    assert fields["remote_mode"] == "chunk"
