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
        scene = root / "sim" / "so101-tabletop-mujoco"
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
    if "so101-tabletop-mujoco" in resolve_env_path(sim_env):
        return sim_scene_kwargs(instruction=instruction)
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
