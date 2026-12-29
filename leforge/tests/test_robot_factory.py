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

from leforge.robot_factory import create_robot, normalize_robot_backend, robot_cli_args
from leforge.sim_runtime import envhub_cli_args, sim_scene_kwargs


def test_normalize_robot_backend_rejects_unknown_values() -> None:
    assert normalize_robot_backend("sim") == "sim"
    assert normalize_robot_backend("hardware") == "hardware"
    assert normalize_robot_backend(None) == "hardware"
    with pytest.raises(ValueError, match="Unsupported robot backend"):
        normalize_robot_backend("typo")


def test_robot_cli_args_select_sim_envhub_without_serial_fields() -> None:
    args = robot_cli_args(
        backend="sim",
        sim_env="",
        sim_task_id=0,
        sim_task="grasp the blue ball",
    )

    assert "--robot.type=sim" in args
    assert "--robot.env.type=envhub" in args
    assert "--robot.env.task_id=0" in args
    assert any(arg.startswith("--robot.env.make_env_kwargs=") and "grasp the blue ball" in arg for arg in args)
    assert not any(arg.startswith("--robot.port=") for arg in args)


def test_shared_sim_runtime_builds_same_env_kwargs_for_robot_and_eval() -> None:
    kwargs = sim_scene_kwargs(
        instruction="grasp the blue ball",
        episode_length=400,
        action_smooth=0.2,
        grasp_assist=False,
    )
    robot_args = envhub_cli_args(prefix="--robot.env", hub_path="/tmp/scene", make_env_kwargs=kwargs)
    eval_args = envhub_cli_args(prefix="--env", hub_path="/tmp/scene", make_env_kwargs=kwargs)

    assert kwargs["cameras"] == {"up": "top", "side": "front", "wrist": "wrist_cam"}
    assert kwargs["instruction"] == "grasp the blue ball"
    assert kwargs["episode_length"] == 400
    assert kwargs["action_smooth"] == 0.2
    assert kwargs["grasp_assist"] is False
    assert any(arg.startswith("--robot.env.make_env_kwargs=") for arg in robot_args)
    assert any(arg.startswith("--env.make_env_kwargs=") for arg in eval_args)


def test_create_sim_robot_uses_envhub_without_serial_fields(monkeypatch) -> None:
    created: dict = {}

    class _SimRobot:
        def __init__(self, config) -> None:
            created["config"] = config

    monkeypatch.setattr("lerobot.robots.sim_robot.SimRobot", _SimRobot)
    robot = create_robot(
        backend="sim",
        follower_port="",
        follower_config_name="",
        sim_task_id=0,
        sim_task="grasp the blue ball",
        sim_episode_length=1234,
    )

    assert isinstance(robot, _SimRobot)
    config = created["config"]
    assert config.id == "leforge_sim"
    assert config.task_id == 0
    assert config.env.type == "envhub"
    assert config.env.trust_remote_code is True
    assert config.env.make_env_kwargs["instruction"] == "grasp the blue ball"
    assert config.env.make_env_kwargs["cameras"] == {"up": "top", "side": "front", "wrist": "wrist_cam"}
    assert config.env.make_env_kwargs["episode_length"] == 1234
    assert config.env.hub_path


def test_create_hardware_robot_preserves_follower_configuration(monkeypatch) -> None:
    created: dict = {}

    class _Follower:
        def __init__(self, config) -> None:
            created["config"] = config

    monkeypatch.setattr("lerobot.robots.so_follower.SO101Follower", _Follower)
    robot = create_robot(
        backend="hardware",
        follower_port="/dev/ttyACM0",
        follower_config_name="follower_a",
        ema_alpha=0.2,
    )

    assert isinstance(robot, _Follower)
    config = created["config"]
    assert config.port == "/dev/ttyACM0"
    assert config.id == "follower_a"
    assert config.ema_alpha == 0.2
