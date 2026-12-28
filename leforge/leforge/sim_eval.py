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

"""Closed-loop simulation evaluation: lerobot-eval + EnvHub (MuJoCo).

Runs in a subprocess because rendering needs its own process. The tabletop
scene is vendored in this repo under ``leforge/sim/so101-tabletop-mujoco`` and is the
default environment (no Hub download); a Hub repo id or local path overrides it.
MuJoCo renders offscreen through EGL on Linux (no X display needed) and through
WGL on Windows; set MUJOCO_GL=glfw to render on a display instead.
Scores rank checkpoints against each other; acceptance stays on the real robot.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .sim_runtime import (
    DEFAULT_ENV_HUB,
    bin_scene_dir,
    builtin_scene_dir,
    envhub_cli_args,
    ordered_tabletop_cameras,
    resolve_env_path,
    scene_profile,
    scene_variants,
)

logger = logging.getLogger(__name__)

_IS_WINDOWS = os.name == "nt"


def available_environments() -> list[dict]:
    """Entries for the 环境仓库 picker: builtin scene, local scene dirs, Hub default."""
    entries = [{"label": "内置场景（leforge/sim/so101-tabletop-mujoco）", "value": "", "kind": "builtin"}]
    repo_root = Path(__file__).resolve().parents[2]
    sim_root = repo_root / "leforge" / "sim"
    builtin = builtin_scene_dir()
    if builtin is not None:
        sim_root = builtin.parent
    bin_scene = bin_scene_dir()
    if sim_root.is_dir():
        for d in sorted(sim_root.iterdir()):
            if not (d.is_dir() and (d / "env.py").is_file()):
                continue
            if builtin is not None and d.resolve() == builtin.resolve():
                continue
            entries.append({
                "label": "SO-101 料框" if d == bin_scene else f"本地：{d.name}",
                "value": str(d), "kind": "local", "robot_tasks": d == bin_scene,
            })
    entries.append({"label": f"Hub：{DEFAULT_ENV_HUB}", "value": DEFAULT_ENV_HUB, "kind": "hub"})
    for entry in entries:
        if entry["kind"] != "hub":
            try:
                profile = scene_profile(resolve_env_path(entry["value"]))
            except ValueError as exc:
                logger.warning("场景任务配置错误，%s", exc)
                continue
            if profile.tasks:
                entry.update(
                    tasks=list(profile.tasks),
                    default_task=profile.default_task,
                    expert_tasks=list(profile.expert_tasks),
                )
    return entries


_ENV_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")


def create_local_environment(name: str) -> dict:
    """Copy the builtin scene into sim/<name>/ so it can be edited and picked."""
    name = (name or "").strip().lower()
    if not _ENV_NAME_RE.fullmatch(name):
        raise ValueError("场景名需为 2–41 位小写字母、数字、下划线或连字符（以字母/数字开头）")
    builtin = builtin_scene_dir()
    if builtin is None:
        raise ValueError("内置场景缺失，无法复制")
    target = builtin.parent / name
    if target.exists():
        raise ValueError(f"场景目录已存在：{target}")
    shutil.copytree(
        builtin,
        target,
        ignore=shutil.ignore_patterns(".cache", "__pycache__", "MUJOCO_LOG.TXT"),
    )
    return {"label": f"本地：{name}", "value": str(target), "kind": "local"}


def open_scene_in_viewer(value: str | None) -> dict:
    """Launch leforge/sim/view_sim.py (MuJoCo window) on a local scene of this repo."""
    resolved = Path(resolve_env_path(value))
    repo_root = Path(__file__).resolve().parents[2]
    sim_roots = [(repo_root / "leforge" / "sim").resolve()]
    builtin = builtin_scene_dir()
    if builtin is not None:
        # 打包安装（uv tool）时 site-packages 旁边没有 sim/，但 ~/LeForge/sim 仍带着场景。
        sim_roots.append(builtin.parent.resolve())
    try:
        resolved = resolved.resolve()
    except OSError:
        return {"launched": False, "error": f"无法解析场景目录：{resolved}"}
    matched = next((root for root in sim_roots if root in resolved.parents), None)
    if matched is None or not resolved.is_dir() or not (resolved / "env.py").is_file():
        raise ValueError("只能打开本机 sim/ 下的场景目录（Hub 仓库请先在列表里选本机场景）")
    xml = resolved / "so101_tabletop.xml"
    if not xml.is_file():
        candidates = sorted(resolved.glob("*.xml"))
        if not candidates:
            raise ValueError(f"场景目录里没有 XML：{resolved}")
        xml = candidates[0]
    env = os.environ.copy()
    env["MUJOCO_GL"] = "glfw"
    if not _IS_WINDOWS and "DISPLAY" not in env:
        raise ValueError("当前 LeForge 进程没有图形显示（DISPLAY 未设置），无法打开 MuJoCo 窗口")
    viewer = next(
        (p for p in (matched / "view_sim.py", repo_root / "leforge" / "sim" / "view_sim.py") if p.is_file()),
        None,
    )
    if viewer is None:
        raise ValueError(f"找不到查看器脚本 view_sim.py（在 {matched} 下）")
    with open(Path(tempfile.gettempdir()) / "leforge-viewer.log", "ab") as log:
        subprocess.Popen(
            [sys.executable, str(viewer), "--scene", str(xml)],
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(resolved),
            **_detached_kwargs(),
        )
    return {"launched": True, "scene": str(xml)}


def _policy_type(checkpoint_path: str) -> str:
    try:
        cfg = json.loads((Path(checkpoint_path) / "config.json").read_text(encoding="utf-8"))
        return str(cfg.get("type") or "").lower()
    except (OSError, json.JSONDecodeError):
        return ""


def policy_supports_temporal_ensemble(checkpoint_path: str) -> bool:
    """Whether the checkpoint's policy implements temporal ensembling (ACT today).

    Checked against the policy config dataclass so future policies that add the
    knob work without changes here; unknown configs fall back to the type name.
    """
    ptype = _policy_type(checkpoint_path)
    if not ptype:
        return False
    try:
        import dataclasses

        from lerobot.configs.policies import PreTrainedConfig

        cls = PreTrainedConfig.get_choice_class(ptype)
        return "temporal_ensemble_coeff" in {f.name for f in dataclasses.fields(cls)}
    except Exception:
        return ptype == "act"


def _append_action_replay_flags(
    cmd: list[str],
    checkpoint_path: str,
    replan_steps: int,
    temporal_ensemble: float | None,
) -> tuple[int, str]:
    """Append policy action-replay overrides and return (actual steps, note).

    ACT checkpoints usually store ``n_action_steps=100``. Open-loop evaluation
    defaults to a 20-step cap so contact feedback can correct the approach;
    checkpoint values below the cap are preserved. Temporal ensembling is the
    explicit exception: it queries every step and requires ``n_action_steps=1``.
    Other policy types keep their checkpoint-native replay behavior.
    """
    steps = max(1, int(replan_steps or 20))
    ptype = _policy_type(checkpoint_path)
    if ptype == "tdmpc":
        config = json.loads((Path(checkpoint_path) / "config.json").read_text(encoding="utf-8"))
        steps = int(config.get("n_action_steps") or 1)
    if temporal_ensemble is not None:
        if policy_supports_temporal_ensemble(checkpoint_path):
            cmd.append(f"--policy.temporal_ensemble_coeff={temporal_ensemble}")
            if ptype == "act":
                cmd.append("--policy.n_action_steps=1")
                steps = 1
        else:
            message = "该策略未实现时序集成（目前 ACT 支持），本次按 checkpoint 原生动作回放执行"
            return steps, message
    elif ptype == "act":
        # Never lengthen a checkpoint that already replans more often than the
        # requested cap (for example n_action_steps=1 or 5).
        try:
            config = json.loads((Path(checkpoint_path) / "config.json").read_text(encoding="utf-8"))
            configured = int(config.get("n_action_steps") or steps)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            configured = steps
        steps = max(1, min(steps, configured))
        cmd.append(f"--policy.n_action_steps={steps}")
    return steps, ""


def _make_env_kwargs(checkpoint_path: str, env_hub_path: str) -> dict:
    """Map checkpoint camera names through the shared tabletop scene contract."""
    if not scene_profile(env_hub_path).tabletop:
        return {}
    config_path = Path(checkpoint_path) / "config.json"
    if not config_path.is_file():
        return {}
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    names = [
        key.removeprefix("observation.images.")
        for key in (config.get("input_features") or {})
        if key.startswith("observation.images.")
    ]
    cameras = ordered_tabletop_cameras(names)
    kwargs = {"cameras": cameras} if cameras else {}
    if config.get("type") == "tdmpc" and names:
        # TDMPC's image encoder is built for the training resolution.
        shapes = [config["input_features"][f"observation.images.{name}"].get("shape") for name in names]
        if any(shape != shapes[0] for shape in shapes):
            raise ValueError("TDMPC 仿真相机需要相同的训练分辨率")
        if shapes[0] and len(shapes[0]) == 3:
            _, height, width = shapes[0]
            kwargs.update(observation_height=height, observation_width=width)
    return kwargs


def _ball_centers_px(rgb) -> dict:
    """Red/blue ball centroids (pixels) in an up-camera frame; None if not visible."""
    import numpy as np

    r = rgb[..., 0].astype(int)
    g = rgb[..., 1].astype(int)
    b = rgb[..., 2].astype(int)
    out = {}
    for name, mask in (
        ("red", (r > 120) & (g < 90) & (b < 90)),
        ("blue", (b > 120) & (r < 90)),
    ):
        ys, xs = np.nonzero(mask)
        out[name] = [round(float(xs.mean()), 1), round(float(ys.mean()), 1)] if len(xs) > 20 else None
    return out


def diagnose_recordings(run_dir: Path, checkpoint_path: str) -> dict:
    """Did the arm react to the ball at all? Combine the eval recording with the
    checkpoint's training stats.

    ``--eval.recording=true`` saves every step's actions and camera frames as a
    LeRobot dataset under ``run_dir/recordings``. From it we compute:

    * per-episode ball positions (read off the first up frame),
    * cross-episode action-trajectory spread (normalized by the pooled action
      std): near zero means the arm replays the same motion regardless of where
      the balls are — the policy is effectively ignoring vision,
    * sim-vs-train domain gap per camera: mean/std shift of the recorded frames
      against the normalizer stats the policy was trained with.
    """
    import numpy as np

    root = run_dir / "recordings"
    # Layouts: recordings/env_i (single task) or recordings/<task>/env_i.
    dirs = sorted({p.parent for p in root.rglob("meta") if p.is_dir()}) if root.is_dir() else []
    if not dirs:
        return {"error": "没有录制数据（recordings 目录缺失）"}

    from lerobot.datasets import LeRobotDataset

    episodes: list[dict] = []
    trajs: list = []
    frames: dict[str, list] = {"up": [], "side": [], "wrist": []}
    ep_no = 0
    for d in dirs:
        ds = LeRobotDataset(repo_id="eval_recording", root=str(d))
        hf = ds.hf_dataset
        ep_ids = hf["episode_index"]
        for ep in range(int(max(ep_ids)) + 1):
            idxs = [i for i, e in enumerate(ep_ids) if e == ep]
            if not idxs:
                continue
            acts = np.asarray([hf[i]["action"] for i in idxs], dtype=np.float64)
            trajs.append(acts[:150])
            first = ds[idxs[0]]
            balls: dict = {}
            for cam in frames:
                key = f"observation.images.{cam}"
                if key not in first:
                    continue
                img = first[key]
                arr = (img.permute(1, 2, 0).numpy() * 255).astype(np.uint8)
                if cam == "up":
                    balls = _ball_centers_px(arr)
                if len(frames[cam]) < 30:
                    frames[cam].append(arr)
            episodes.append({"episode": ep_no, "balls_up_px": balls, "steps": len(idxs)})
            ep_no += 1

    diag: dict = {"episodes": episodes}
    if len(trajs) >= 2:
        t = min(len(x) for x in trajs)
        a = np.stack([x[:t] for x in trajs])  # (E, T, 6)
        std = a.reshape(-1, a.shape[-1]).std(axis=0) + 1e-6
        an = (a - a.mean(axis=(0, 1))) / std
        pair = [
            float(np.linalg.norm(an[i] - an[j]) / np.sqrt(6 * t))
            for i in range(len(a))
            for j in range(i + 1, len(a))
        ]
        spread = float(np.mean(pair))
        within = float(
            np.mean([np.linalg.norm(np.diff(x, axis=0)) / np.sqrt(6 * max(t - 1, 1)) for x in an])
        )
        raw = float(
            np.mean(
                [
                    np.linalg.norm(a[i] - a[j]) / np.sqrt(6 * t)
                    for i in range(len(a))
                    for j in range(i + 1, len(a))
                ]
            )
        )
        diag.update(traj_spread_norm=round(spread, 3), traj_spread_deg=round(raw, 2), within_motion_norm=round(within, 3))
        if spread < 0.05:
            verdict = "各集轨迹几乎相同：机械臂动作对球的位置基本无响应，视觉未起作用"
        elif spread < 0.2:
            verdict = "各集轨迹差异很小：对球位置响应弱，视觉利用不足"
        else:
            verdict = "各集轨迹随画面变化，但需结合域差判断是否为有效追球"
    else:
        verdict = "只有一集录制，无法比较轨迹差异（建议 ≥3 集）"

    try:
        from safetensors.torch import load_file

        # Feature ACT uses calibrated RGB localisation and has no image normalizer.
        checkpoint = Path(checkpoint_path)
        stats = {} if (checkpoint / "grasp_act.json").is_file() else load_file(
            str(checkpoint / "policy_preprocessor_step_3_normalizer_processor.safetensors")
        )
        gap = {}
        for cam, arrs in frames.items():
            mk, sk = f"observation.images.{cam}.mean", f"observation.images.{cam}.std"
            if not arrs or mk not in stats or sk not in stats:
                continue
            sim = np.stack(arrs).astype(np.float64) / 255.0
            sim_mean = sim.mean(axis=(0, 1, 2))
            sim_std = sim.std(axis=(0, 1, 2)) + 1e-6
            tm = stats[mk].numpy().flatten()
            ts = stats[sk].numpy().flatten() + 1e-6
            gap[cam] = {
                "mean_abs_shift": round(float(np.abs(sim_mean - tm).mean()), 3),
                "std_ratio": round(float((sim_std / ts).mean()), 2),
            }
        if gap:
            diag["domain_gap"] = gap
            worst = max(g["mean_abs_shift"] for g in gap.values())
            if worst > 0.2:
                verdict += (
                    f"；但仿真画面与训练画面差异大（最大均值差 {worst}），"
                    "策略在半盲状态下动作，轨迹变化不等于有效追球"
                )
            else:
                verdict += "；画面分布与训练接近，轨迹变化可视为对球位的响应"
    except Exception as exc:  # stats are a bonus, never fail the diagnosis over them
        logger.warning("Domain-gap stats unavailable: %s", exc)
    diag["verdict"] = verdict

    try:
        (run_dir / "diagnostics.json").write_text(json.dumps(diag, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not write diagnostics.json: %s", exc)
    return diag


# tqdm writes "Stepping through eval batches:  40%|██| 2/5 [00:30<00:45, ...]"
_PROGRESS_RE = re.compile(r"(\d+)/(\d+)\s*\[")


def _detached_kwargs() -> dict:
    """Popen kwargs that detach the child so it outlives this server process.

    POSIX gets its own session (``setsid``); Windows has no sessions, so a new
    process group is the closest equivalent — and ``start_new_session`` is
    POSIX-only, hence the split rather than one shared kwarg.
    """
    if _IS_WINDOWS:
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return {"creationflags": flags} if flags else {}
    return {"start_new_session": True}


_WINDOWS_GL_PROBE = """
import mujoco
m = mujoco.MjModel.from_xml_string('<mujoco><worldbody><geom type="plane" size="1 1 .1"/></worldbody></mujoco>')
d = mujoco.MjData(m)
r = mujoco.Renderer(m, 64, 64)
r.update_scene(d)
r.render()
r.close()
print("render ok")
"""


def _probe_windows_gl(env: dict[str, str], gl: str) -> bool:
    """Try one MuJoCo GL backend in a disposable child process."""
    probe_env = env.copy()
    probe_env["MUJOCO_GL"] = gl
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _WINDOWS_GL_PROBE],
            env=probe_env,
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:  # noqa: BLE001 — a probe must never abort the eval
        logger.warning("MuJoCo %s probe failed to start: %s", gl, exc)
        return False
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        logger.warning("MuJoCo %s probe failed: %s", gl, " | ".join(detail))
        return False
    return True


def _select_windows_gl(env: dict[str, str]) -> None:
    """Use WGL when possible, otherwise GLFW; leave a clear error if neither works."""
    requested = (env.get("MUJOCO_GL") or "").lower()
    if requested == "glfw":
        return
    for gl in ("wgl", "glfw"):
        if _probe_windows_gl(env, gl):
            env["MUJOCO_GL"] = gl
            if requested and requested != gl:
                logger.warning("MUJOCO_GL=%s unavailable on this Windows session; using %s", requested, gl)
            return
    env["MUJOCO_GL"] = requested or "wgl"
    logger.error(
        "Neither WGL nor GLFW could create a MuJoCo renderer. Update the GPU driver, "
        "run from a local desktop session, or set MUJOCO_GL=glfw explicitly."
    )


def _kill_proc_tree(proc: subprocess.Popen, force: bool = False) -> None:
    """Signal the eval's whole process tree (it is spawned as its own group).

    Windows has neither process groups to signal nor SIGKILL: terminate every
    descendant through psutil instead, escalating to kill() like ``force``.
    """
    if _IS_WINDOWS:
        try:
            import psutil

            parent = psutil.Process(proc.pid)
            victims = parent.children(recursive=True) + [parent]
        except Exception:  # noqa: BLE001 — gone already, or access denied
            victims = []
        for victim in victims:
            with contextlib.suppress(Exception):
                if force:
                    victim.kill()
                else:
                    victim.terminate()
        with contextlib.suppress(Exception):
            proc.wait(timeout=5)
        return

    sig = signal.SIGKILL if force else signal.SIGTERM
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError):
        with contextlib.suppress(ProcessLookupError):
            proc.send_signal(sig)


def parse_progress(log_path: Path) -> dict | None:
    """Batch progress from the eval tqdm line, read off the log tail."""
    try:
        with open(log_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 8192))
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    matches = _PROGRESS_RE.findall(tail)
    if not matches:
        return None
    done, total = matches[-1]
    return {"batches_done": int(done), "batches_total": int(total)}


def _recording_footprint(checkpoint_path: str, steps: int) -> tuple[float, int]:
    """RAM for one env's recording buffer (GB) and the camera count.

    ``--eval.recording=true`` keeps an episode's frames in memory until the env
    truncates and the writer flushes them, so the peak scales with
    steps × cameras × H × W × 3.
    """
    try:
        cfg = json.loads((Path(checkpoint_path) / "config.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0.0, 0
    bytes_per_step = 0
    n_cams = 0
    for key, feat in (cfg.get("input_features") or {}).items():
        if not key.startswith("observation.images."):
            continue
        shape = (feat or {}).get("shape") or []
        if len(shape) != 3:
            continue
        n_cams += 1
        bytes_per_step += int(shape[0]) * int(shape[1]) * int(shape[2])
    return bytes_per_step * steps / 1e9, n_cams


def _safe_batch_size(requested: int, per_env_gb: float, reserve_gb: float = 5.0) -> int:
    """Largest batch whose recording buffers fit in free RAM next to the policy.

    ``per_env_gb`` must already include the encoder's transient copy: the
    buffered frames stay resident while each episode is flushed to video.
    """
    if per_env_gb <= 0 or requested <= 1:
        return requested
    try:
        import psutil

        avail_gb = psutil.virtual_memory().available / 1e9
    except Exception:
        return requested
    budget = max(1.0, avail_gb * 0.6 - reserve_gb)
    return max(1, min(requested, int(budget // per_env_gb)))


def _aggregate_variants(entries: list[dict]) -> dict:
    totals = [entry["result"].get("overall") or {} for entry in entries]
    count = sum(int(t.get("n_episodes") or 0) for t in totals)
    successes = sum(int(t.get("n_success") or 0) for t in totals)
    reward = sum(float(t.get("avg_max_reward") or 0) * int(t.get("n_episodes") or 0) for t in totals)
    return {
        "n_episodes": count,
        "n_success": successes,
        "pc_success": 100.0 * successes / count if count else 0.0,
        "avg_max_reward": reward / count if count else 0.0,
    }


def run_sim_eval(
    *,
    checkpoint_path: str,
    run_dir: str,
    env_hub_path: str | None = None,
    n_episodes: int = 10,
    batch_size: int = 1,
    seed: int = 1000,
    max_episode_steps: int | None = None,
    action_smooth: float = 0.0,
    temporal_ensemble: float | None = None,
    replan_steps: int = 20,
    grasp_assist: bool = False,
    cancel_event=None,
    env_extra: dict | None = None,
    variants: str = "none",
    task: str = "",
    job_dir: str | Path | None = None,
) -> dict:
    """Run closed-loop SimRobot evaluation; results and videos land under ``run_dir``.

    ``run_dir`` is ``<job_dir>/sim_eval/<timestamp>`` so video paths can be
    served relative to the job directory, like the offline evaluator's charts.
    """
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    job_dir = Path(job_dir) if job_dir is not None else run_dir.parent.parent
    log_path = run_dir / "log.txt"
    env_hub_path = resolve_env_path(env_hub_path)

    profile = scene_profile(env_hub_path)
    env_extra = dict(env_extra or {})
    if profile.tabletop and env_extra.pop("grasp_assist", grasp_assist) != grasp_assist:
        raise ValueError("抓取辅助设置不一致，请使用评测的 grasp_assist 开关")
    instruction = task.strip() or env_extra.get("instruction") or profile.default_task
    if profile.tasks and instruction not in profile.tasks:
        raise ValueError(f"该场景没有任务 {instruction!r}，可选任务 {list(profile.tasks)}")
    if instruction:
        env_extra["instruction"] = instruction
    variant_mode = (variants or "none").strip().lower()
    run_config = {"task": instruction, "seed": seed, "variant_mode": variant_mode}
    if variant_mode != "none":
        entries = scene_variants(Path(env_hub_path), variant_mode)
        sub: list[dict] = []
        for item in entries:
            if cancel_event is not None and cancel_event.is_set():
                break
            name = item["name"]
            randomize = {**(env_extra.get("randomize") or {}), **item.get("randomize", {})}
            result = run_sim_eval(
                checkpoint_path=checkpoint_path,
                run_dir=str(run_dir / name),
                env_hub_path=env_hub_path,
                n_episodes=n_episodes,
                batch_size=batch_size,
                seed=seed,
                max_episode_steps=max_episode_steps,
                action_smooth=action_smooth,
                temporal_ensemble=temporal_ensemble,
                replan_steps=replan_steps,
                grasp_assist=grasp_assist,
                cancel_event=cancel_event,
                env_extra={**env_extra, "randomize": randomize},
                job_dir=job_dir,
            )
            sub.append({"name": name, "split": item["split"], "result": result})
        if cancel_event is not None and cancel_event.is_set():
            return {"cancelled": True, "exit_code": 130, "run_dir": run_dir.relative_to(job_dir).as_posix()}
        ok = all(entry["result"].get("success") for entry in sub)
        by_split = {
            split: _aggregate_variants([entry for entry in sub if entry["split"] == split])
            for split in sorted({entry["split"] for entry in sub})
        }
        return {
            **run_config,
            "success": ok,
            "exit_code": 0 if ok else 1,
            "overall": _aggregate_variants(sub),
            "by_split": by_split,
            "variants": sub,
            "grasp_assist": grasp_assist,
            "ranking_eligible": not grasp_assist,
            "notes": "",
            "run_dir": run_dir.relative_to(job_dir).as_posix(),
        }

    steps = int(max_episode_steps or 400)
    buffer_gb, n_cams = _recording_footprint(checkpoint_path, steps)
    peak_gb = buffer_gb * 2
    is_tabletop = profile.tabletop
    notes = ""
    env_kwargs = _make_env_kwargs(checkpoint_path, env_hub_path)
    if max_episode_steps and is_tabletop:
        env_kwargs["episode_length"] = int(max_episode_steps)
    if action_smooth > 0 and is_tabletop:
        env_kwargs["action_smooth"] = float(action_smooth)
    if grasp_assist:
        if is_tabletop:
            env_kwargs["grasp_assist"] = True
        else:
            message = "该环境未实现抓取辅助，本次按纯策略评测执行"
            notes = message
            logger.warning("grasp_assist requested but unsupported: %s", env_hub_path)
            grasp_assist = False
    if env_extra:
        env_kwargs.update(env_extra)

    policy_flags: list[str] = []
    action_steps, action_notes = _append_action_replay_flags(
        policy_flags, checkpoint_path, replan_steps, temporal_ensemble
    )
    if action_notes:
        notes = f"{notes}；{action_notes}" if notes else action_notes
        logger.warning("temporal_ensemble requested but unsupported: %s", checkpoint_path)

    if is_tabletop:
        # SimRobot is sequential: one policy, one scene, one episode at a time.
        # This is the same Robot runtime used by teleop/record/inference/replay.
        if batch_size != 1:
            sequential_note = f"batch_size {batch_size}→1：SimRobot 统一运行时按集顺序评测"
            notes = f"{notes}；{sequential_note}" if notes else sequential_note
        cmd = [
            sys.executable,
            "-m",
            "leforge.sim_eval_runtime",
            f"--policy-path={checkpoint_path}",
            f"--run-dir={run_dir}",
            f"--env-hub-path={env_hub_path}",
            f"--n-episodes={n_episodes}",
            f"--seed={seed}",
            f"--max-episode-steps={steps}",
            f"--replan-steps={action_steps}",
            f"--action-smooth={action_smooth}",
            f"--env-extra={json.dumps(env_kwargs)}",
        ]
        if env_kwargs.get("instruction"):
            cmd.append(f"--task={env_kwargs['instruction']}")
        if temporal_ensemble is not None and not action_notes:
            cmd.append(f"--temporal-ensemble={temporal_ensemble}")
        if grasp_assist:
            cmd.append("--grasp-assist")
    else:
        # Non-SO101 EnvHubs keep LeRobot's vectorized evaluator.
        safe_batch = _safe_batch_size(batch_size, peak_gb)
        if safe_batch < batch_size:
            notes = (
                f"batch_size {batch_size}→{safe_batch}：每集 {steps} 步 × {n_cams} 路相机，"
                f"录制缓冲 {buffer_gb:.1f} GB/路，本机可用内存不够"
            )
            logger.warning(notes)
        cmd = [
            sys.executable,
            "-m",
            "lerobot.scripts.lerobot_eval",
            f"--policy.path={checkpoint_path}",
            f"--eval.n_episodes={n_episodes}",
            f"--eval.batch_size={safe_batch}",
            "--eval.use_async_envs=false",
            f"--output_dir={run_dir}",
            f"--seed={seed}",
            "--eval.recording=true",
            *policy_flags,
            *envhub_cli_args(
                prefix="--env",
                hub_path=env_hub_path,
                make_env_kwargs=env_kwargs,
            ),
        ]
        if max_episode_steps:
            cmd.append(f"--eval.max_episode_steps={max_episode_steps}")

    env = os.environ.copy()
    # EGL renders offscreen without an X display on Linux; Windows has no EGL,
    # but WGL renders offscreen through the regular OpenGL driver. glfw is the
    # opt-in "show a window" fallback on both.
    if _IS_WINDOWS:
        _select_windows_gl(env)
    else:
        env.setdefault("MUJOCO_GL", "egl")
    if env["MUJOCO_GL"] == "glfw" and not _IS_WINDOWS:
        env.setdefault("DISPLAY", ":0")
    env["PYTHONUNBUFFERED"] = "1"
    # Keep child stdout/stderr and the log tail in one encoding on Windows too.
    env["PYTHONIOENCODING"] = "utf-8"

    logger.info("Sim eval: %s", " ".join(cmd))
    with open(log_path, "wb") as log_handle:
        proc = subprocess.Popen(
            cmd,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(run_dir),
            **_detached_kwargs(),
        )
    (run_dir / "proc.pid").write_text(str(proc.pid), encoding="utf-8")

    cancelled = False
    cancel_sent_at: float | None = None
    while proc.poll() is None:
        if cancel_event is not None and cancel_event.is_set():
            if cancel_sent_at is None:
                cancelled = True
                cancel_sent_at = time.time()
                _kill_proc_tree(proc)
            elif time.time() - cancel_sent_at > 5:
                _kill_proc_tree(proc, force=True)
        time.sleep(0.5)
    exit_code = proc.returncode

    rel_run = run_dir.relative_to(job_dir)
    if cancelled:
        return {"cancelled": True, "exit_code": exit_code, "run_dir": rel_run.as_posix()}

    info_path = run_dir / "eval_info.json"
    if exit_code == 0 and info_path.is_file():
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return {
                "success": False,
                "exit_code": exit_code,
                "error": f"eval_info.json 解析失败: {exc}",
                "run_dir": rel_run.as_posix(),
            }
        videos = []
        for p in info.get("overall", {}).get("video_paths", []):
            try:
                rel = Path(p).resolve().relative_to(job_dir.resolve())
            except ValueError:
                continue
            if (job_dir / rel).is_file():
                videos.append(rel.as_posix())
        try:
            diagnostics = diagnose_recordings(run_dir, checkpoint_path)
        except Exception as exc:
            logger.error("Sim eval diagnosis failed: %s", exc, exc_info=True)
            diagnostics = {"error": str(exc)}
        # Per-episode env metrics (collisions, limits, success cycle steps and grasp diagnostics).
        grasp_keys = (
            "gripper_ball_min_distance_m",
            "gripper_ball_contact_steps",
            "gripper_closing_contact_steps",
            "gripper_ball_first_contact_step",
            "gripper_ball_max_force_n",
            "gripper_action_min",
            "max_lift_m",
            "bilateral_grip",
            "grasp_stable_steps",
            "grasp_max_stable_steps",
            "stable_grasp",
            "ball_state_corrections",
            "placement_stable_steps",
            "grasp_assist_used",
            "grasp_assist_attached",
            "grasp_assist_steps",
            "grasp_assist_attach_step",
        )
        collected: dict[str, list[float]] = {
            "collisions": [],
            "limit_violations": [],
            "cycle_steps": [],
            **{key: [] for key in grasp_keys},
        }
        grasp_rows: list[dict[str, float]] = []
        for task_info in info.get("per_task") or []:
            for row in (task_info.get("metrics") or {}).get("env_metrics") or []:
                if not isinstance(row, dict):
                    continue
                for key in collected:
                    value = row.get(key)
                    if isinstance(value, (int, float)):
                        collected[key].append(float(value))
                if any(key in row for key in grasp_keys):
                    grasp_rows.append({key: float(row.get(key, 0.0) or 0.0) for key in grasp_keys if key in row})
        precision = {
            "gripper_ball_min_distance_m": 6,
            "gripper_ball_max_force_n": 3,
            "gripper_action_min": 2,
            "max_lift_m": 4,
        }
        env_metrics = {
            key: (round(sum(values) / len(values), precision.get(key, 2)) if values else None)
            for key, values in collected.items()
        }
        grasp_summary = {
            "episodes": len(grasp_rows),
            "no_contact": 0,
            "contact_no_lift": 0,
            "slipped": 0,
            "lifted": 0,
        }
        for row in grasp_rows:
            # New lift scenes report the sustained pinch separately. Retain
            # the height diagnostic for old scenes and placement tasks.
            peak = row.get("max_lift_m", 0.0)
            if row.get("stable_grasp", peak >= 0.05):
                grasp_summary["lifted"] += 1
            elif row.get("gripper_ball_contact_steps", 0.0) <= 0:
                grasp_summary["no_contact"] += 1
            elif peak >= 0.01:
                grasp_summary["slipped"] += 1
            else:
                grasp_summary["contact_no_lift"] += 1
        overall = dict(info.get("overall") or {})
        overall["env_metrics"] = env_metrics
        return {
            **run_config,
            "success": True,
            "exit_code": 0,
            "overall": overall,
            "per_group": info.get("per_group", {}),
            "videos": videos,
            "diagnostics": diagnostics,
            "grasp_summary": grasp_summary,
            "action_steps": action_steps,
            "grasp_assist": grasp_assist,
            "ranking_eligible": not grasp_assist,
            "notes": notes,
            "run_dir": rel_run.as_posix(),
        }

    try:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
    except OSError:
        tail = ""
    return {
        "success": False,
        "exit_code": exit_code,
        "error": (
            f"仿真评测被系统 OOM 杀掉（SIGKILL，退出码 {exit_code}）。"
            f"batch_size={batch_size}、每集 {steps} 步 × {n_cams} 路相机，"
            f"录制缓冲 {buffer_gb * batch_size:.1f} GB（编码峰值约 {peak_gb * batch_size:.1f} GB），"
            "超出本机可用内存；"
            "降低 batch_size 或每集步数后重试"
            if exit_code in (-9, 137)
            else f"仿真评测退出码 {exit_code}"
        ),
        "log_tail": tail,
        "grasp_assist": grasp_assist,
        "ranking_eligible": not grasp_assist,
        "notes": notes,
        "run_dir": rel_run.as_posix(),
    }
