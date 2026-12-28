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

"""Shared simulation scene configuration for Robot and evaluation entry points."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_ENV_HUB = "lerobot/so101-tabletop-mujoco"
BUILTIN_ALIASES = {"", "builtin", "local", "内置"}
TABLETOP_SCENE_CAMERAS = {"top", "front", "wrist_cam"}
TABLETOP_CAMERA_ALIASES = {"up": "top", "side": "front", "wrist": "wrist_cam"}
DEFAULT_TABLETOP_CAMERAS = {
    "up": "top",
    "side": "front",
    "wrist": "wrist_cam",
}


def builtin_scene_dir() -> Path | None:
    """The vendored tabletop scene, if this checkout or ~/LeForge carries it."""
    for root in (Path(__file__).resolve().parents[2], Path.home() / "LeForge"):
        scene = root / "leforge" / "sim" / "so101-tabletop-mujoco"
        if (scene / "env.py").is_file() and (scene / "so101_tabletop.xml").is_file():
            return scene
    return None


def resolve_env_path(value: str | None) -> str:
    """Empty/builtin aliases resolve to the vendored scene; other values pass through."""
    value = (value or "").strip()
    if value in BUILTIN_ALIASES:
        scene = builtin_scene_dir()
        if scene is not None:
            return str(scene)
        logger.warning("内置仿真场景缺失，回退 Hub 环境 %s", DEFAULT_ENV_HUB)
        return DEFAULT_ENV_HUB
    return value


def bin_scene_dir() -> Path | None:
    tabletop = builtin_scene_dir()
    if tabletop is not None:
        scene = tabletop.with_name("so101-bin-mujoco")
        if (scene / "env.py").is_file() and (scene / "so101_bin.xml").is_file():
            return scene
    return None


def resolve_robot_scene(value: str | None, instruction: str | None) -> str:
    """Resolve the bin scene from its task when recording or replay omits an environment."""
    if not (value or "").strip() and instruction:
        scene = bin_scene_dir()
        if scene is not None and instruction in scene_profile(str(scene)).tasks:
            return str(scene)
    return resolve_env_path(value)


@dataclass(frozen=True)
class SceneProfile:
    tabletop: bool
    tasks: tuple[str, ...] = ()
    default_task: str = ""
    expert_tasks: tuple[str, ...] = ()


def scene_profile(env_path: str) -> SceneProfile:
    """Read local capabilities without importing or running an environment."""
    layout = Path(env_path) / "layout.json"
    legacy = Path(env_path).name == "so101-tabletop-mujoco"
    if not layout.is_file():
        return SceneProfile(legacy)
    try:
        task = json.loads(layout.read_text(encoding="utf-8-sig")).get("task") or {}
    except (ValueError, OSError, AttributeError) as exc:
        if legacy:
            raise ValueError(f"无法读取场景配置 {layout}，{exc}") from exc
        return SceneProfile(False)
    if not isinstance(task, dict) or "runtime" not in task:
        return SceneProfile(legacy)
    if task["runtime"] != "so101_tabletop":
        return SceneProfile(False)
    goals = task.get("goals")
    default = task.get("instruction")
    if not isinstance(goals, dict) or not isinstance(default, str) or default not in goals:
        raise ValueError(f"{layout} 的 task.instruction 必须对应一个 task.goals 条目")
    for name, spec in goals.items():
        if not name.strip() or not isinstance(spec, dict) or not spec.get("target") or not spec.get("goal"):
            raise ValueError(f"{layout} 的任务 {name!r} 缺少 target 或 goal")
    expert = tuple(name for name, spec in goals.items() if spec["goal"] == "lift")
    return SceneProfile(True, tuple(goals), default, expert)


def scene_variants(scene: Path, mode: str) -> list[dict[str, Any]]:
    """Validate all output directory names before launching the first episode."""
    if mode not in ("all", "train", "holdout"):
        raise ValueError("variants 必须是 none/all/train/holdout")
    try:
        spec = json.loads((scene / "variants.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"无法读取 {scene / 'variants.json'}，{exc}") from exc
    if not isinstance(spec, dict):
        raise ValueError("variants.json 顶层需要 train 或 holdout 分组")
    names = set()
    entries = []
    for split in ("train", "holdout"):
        items = spec.get(split, [])
        if not isinstance(items, list):
            raise ValueError(f"variants.json 的 {split} 必须是数组")
        for item in items:
            name = item.get("name") if isinstance(item, dict) else None
            if not isinstance(name, str) or not re.fullmatch(r"[\w-][\w.-]{0,79}", name) or name.endswith("."):
                raise ValueError(f"无效的场景变体名称 {name!r}")
            if name.casefold() in names:
                raise ValueError(f"场景变体名称重复 {name!r}")
            names.add(name.casefold())
            if not isinstance(item.get("randomize", {}), dict):
                raise ValueError(f"{name} 的 randomize 必须是对象")
            if mode in ("all", split):
                entries.append({**item, "split": split})
    if not entries:
        raise ValueError(f"variants.json 中没有 {mode} 变体")
    return entries


def ordered_tabletop_cameras(names: list[str]) -> dict[str, str]:
    """Map checkpoint camera names onto the scene in canonical policy order."""
    cameras: dict[str, str] = {}
    for name in names:
        target = TABLETOP_CAMERA_ALIASES.get(name, name)
        if target not in TABLETOP_SCENE_CAMERAS:
            raise ValueError(
                f"仿真场景没有相机 {name}（可用: top/front/wrist_cam），请换用匹配的环境仓库"
            )
        cameras[name] = target
    ordered = {name: cameras[name] for name in ("up", "side", "wrist") if name in cameras}
    for name in sorted(set(cameras) - set(ordered)):
        ordered[name] = cameras[name]
    return ordered


def sim_scene_kwargs(
    *,
    instruction: str | None = None,
    cameras: dict[str, str] | None = None,
    episode_length: int | None = None,
    action_smooth: float | None = None,
    grasp_assist: bool | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the EnvHub kwargs shared by SimRobot and sim-eval."""
    kwargs: dict[str, Any] = {"cameras": dict(cameras or DEFAULT_TABLETOP_CAMERAS)}
    if instruction:
        kwargs["instruction"] = instruction
    if episode_length is not None:
        kwargs["episode_length"] = int(episode_length)
    if action_smooth is not None:
        kwargs["action_smooth"] = float(action_smooth)
    if grasp_assist is not None:
        kwargs["grasp_assist"] = bool(grasp_assist)
    if extra:
        kwargs.update(extra)
    return kwargs


def sim_env_kwargs(sim_env: str | None, instruction: str | None = None) -> dict[str, Any]:
    """Use tabletop defaults only for the SO-101 scene; keep other EnvHubs generic."""
    profile = scene_profile(resolve_env_path(sim_env))
    if profile.tabletop:
        return sim_scene_kwargs(instruction=instruction or profile.default_task)
    return {"instruction": instruction} if instruction else {}


def envhub_cli_args(
    *,
    prefix: str,
    hub_path: str,
    make_env_kwargs: dict[str, Any] | None = None,
) -> list[str]:
    """Return common EnvHub CLI args for ``--env`` or ``--robot.env``."""
    args = [
        f"{prefix}.type=envhub",
        f"{prefix}.hub_path={hub_path}",
        f"{prefix}.trust_remote_code=true",
    ]
    if make_env_kwargs:
        args.append(f"{prefix}.make_env_kwargs={json.dumps(make_env_kwargs)}")
    return args
