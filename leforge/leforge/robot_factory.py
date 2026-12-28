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

"""Robot backend factory shared by teleoperation, recording and rollout.

The page-facing flows should depend on LeRobot's ``Robot`` interface rather
than on SO-101 serial buses or camera objects. Hardware and simulation then
expose the same action/observation contract to every higher-level feature.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .sim_runtime import envhub_cli_args, resolve_robot_scene, sim_env_kwargs

if TYPE_CHECKING:
    from lerobot.robots.config import RobotConfig
    from lerobot.robots.robot import Robot

ROBOT_BACKEND_HARDWARE = "hardware"
ROBOT_BACKEND_MS6MT = "ms6mt"
ROBOT_BACKEND_SIM = "sim"
DEFAULT_SIM_ROBOT_ID = "leforge_sim"


def normalize_robot_backend(value: str | None) -> str:
    """Map an incoming backend string onto a supported Robot implementation."""
    if value == ROBOT_BACKEND_MS6MT:
        return ROBOT_BACKEND_MS6MT
    return ROBOT_BACKEND_SIM if value == ROBOT_BACKEND_SIM else ROBOT_BACKEND_HARDWARE


def create_robot_config(
    *,
    backend: str,
    ms6mt_mode: str = "preview",
    ms6mt_pgia: bool = False,
    follower_port: str = "",
    follower_config_name: str = "",
    ema_alpha: float | None = None,
    cameras: dict | None = None,
    sim_env: str | None = None,
    sim_task_id: int | None = None,
    sim_task: str | None = None,
    sim_episode_length: int | None = None,
) -> RobotConfig:
    """Map resolved page inputs onto a hardware or simulation RobotConfig.

    Calibration-file discovery stays in the caller because recording and
    teleoperation have different input requirements. Simulation cameras come
    from the environment itself, so hardware camera configs are ignored there.
    """
    backend = normalize_robot_backend(backend)
    if backend == ROBOT_BACKEND_MS6MT:
        from lerobot.robots.ms6mt import MS6MTConfig
        return MS6MTConfig(id="qkm_ms6mt", mode=ms6mt_mode, pgia=ms6mt_pgia, cameras=cameras or {})
    if backend == ROBOT_BACKEND_SIM:
        from lerobot.envs.configs import HubEnvConfig
        from lerobot.robots.sim_robot import SimRobotConfig

        scene = resolve_robot_scene(sim_env, sim_task)
        make_env_kwargs = sim_env_kwargs(scene, sim_task)
        if sim_episode_length is not None:
            make_env_kwargs["episode_length"] = max(1, int(sim_episode_length))
        return SimRobotConfig(
            id=DEFAULT_SIM_ROBOT_ID,
            env=HubEnvConfig(
                hub_path=scene,
                trust_remote_code=True,
                make_env_kwargs=make_env_kwargs,
            ),
            task_id=sim_task_id,
        )

    from lerobot.robots.so_follower import SO101FollowerConfig

    return SO101FollowerConfig(
        port=follower_port,
        id=follower_config_name,
        cameras=cameras or {},
        ema_alpha=ema_alpha,
    )


def robot_cli_args(
    *,
    backend: str,
    follower_port: str = "",
    follower_config_name: str = "",
    sim_env: str | None = None,
    sim_task_id: int | None = None,
    sim_task: str | None = None,
) -> list[str]:
    """Return the common ``--robot.*`` arguments for rollout and replay.

    Camera arguments are appended by the caller because hardware cameras need
    LeForge's frontend-dict formatting, while SimRobot cameras are owned by the
    environment and must not be overridden.
    """
    if backend == ROBOT_BACKEND_MS6MT:
        raise ValueError("MS6MT 不接受 SO-101 的回放或策略下发，请使用机器人配置页。")
    if normalize_robot_backend(backend) == ROBOT_BACKEND_SIM:
        scene = resolve_robot_scene(sim_env, sim_task)
        args = [
            "--robot.type=sim",
            f"--robot.id={DEFAULT_SIM_ROBOT_ID}",
            *envhub_cli_args(
                prefix="--robot.env",
                hub_path=scene,
                make_env_kwargs=sim_env_kwargs(scene, sim_task),
            ),
        ]
        if sim_task_id is not None:
            args.append(f"--robot.env.task_id={sim_task_id}")
        return args

    return [
        "--robot.type=so101_follower",
        f"--robot.port={follower_port}",
        f"--robot.id={follower_config_name}",
    ]


def create_robot(
    *,
    backend: str,
    ms6mt_mode: str = "preview",
    ms6mt_pgia: bool = False,
    follower_port: str = "",
    follower_config_name: str = "",
    ema_alpha: float | None = None,
    cameras: dict | None = None,
    sim_env: str | None = None,
    sim_task_id: int | None = None,
    sim_task: str | None = None,
    sim_episode_length: int | None = None,
) -> Robot:
    """Construct an unconnected follower using the requested backend."""
    config = create_robot_config(
        ms6mt_mode=ms6mt_mode, ms6mt_pgia=ms6mt_pgia,
        backend=backend,
        follower_port=follower_port,
        follower_config_name=follower_config_name,
        ema_alpha=ema_alpha,
        cameras=cameras,
        sim_env=sim_env,
        sim_task_id=sim_task_id,
        sim_task=sim_task,
        sim_episode_length=sim_episode_length,
    )
    if normalize_robot_backend(backend) == ROBOT_BACKEND_SIM:
        from lerobot.robots.sim_robot import SimRobot

        return SimRobot(config)

    if backend == ROBOT_BACKEND_MS6MT:
        from lerobot.robots.ms6mt import MS6MT
        return MS6MT(config)

    from lerobot.robots.so_follower import SO101Follower

    return SO101Follower(config)
