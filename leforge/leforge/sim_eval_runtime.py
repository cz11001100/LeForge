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

"""Closed-loop SO-101 evaluation on the shared SimRobot runtime.

This is the SimRobot counterpart of ``lerobot-eval``: it loads the same policy,
processors and inference engine as rollout, but drives ``SimRobot`` directly so
teleoperation, recording, inference, replay and evaluation share one Robot
implementation and one scene configuration.
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import time
from pathlib import Path

import numpy as np

from lerobot.configs import PreTrainedConfig
from lerobot.configs.video import RGBEncoderConfig
from lerobot.datasets import LeRobotDataset
from lerobot.robots.sim_robot import SimRobot, SimRobotConfig
from lerobot.rollout.configs import BaseStrategyConfig, RolloutConfig
from lerobot.rollout.context import build_rollout_context
from lerobot.rollout.strategies import create_strategy
from lerobot.rollout.strategies.core import send_next_action
from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_STR
from lerobot.utils.cycle_timer import CycleTimer
from lerobot.utils.feature_utils import build_dataset_frame, hw_to_dataset_features
from lerobot.utils.random_utils import set_seed

from .grasp_task import TASKS, checkpoint_task_inputs, task_feature
from .robot_factory import create_robot_config
from .sim_runtime import sim_scene_kwargs

logger = logging.getLogger(__name__)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--policy-path", required=True)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--env-hub-path", required=True)
    parser.add_argument("--n-episodes", type=int, default=10)
    parser.add_argument("--seed", type=int, default=1000)
    parser.add_argument("--max-episode-steps", type=int, default=400)
    parser.add_argument("--task", default="")
    parser.add_argument("--replan-steps", type=int, default=20)
    parser.add_argument("--temporal-ensemble", type=float, default=None)
    parser.add_argument("--action-smooth", type=float, default=0.0)
    parser.add_argument("--grasp-assist", action="store_true")
    parser.add_argument("--env-extra", default="{}")
    parser.add_argument("--device", default="auto")
    return parser.parse_args()


def _device(requested: str) -> str:
    if requested and requested != "auto":
        return requested
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
        if torch.backends.mps.is_available():
            return "mps"
    except Exception:
        pass
    return "cpu"


def _three_view_frame(obs: dict, names: tuple[str, ...] = ("up", "side", "wrist")) -> np.ndarray | None:
    frames = [obs.get(name) for name in names]
    if any(frame is None for frame in frames):
        return None
    return np.concatenate(frames, axis=1)


def _write_eval_info(
    run_dir: Path,
    rows: list[dict],
    video_paths: list[str],
    elapsed_s: float,
) -> dict:
    n_episodes = len(rows)
    n_success = sum(bool(row.get("success")) for row in rows)
    rewards = [float(row.get("reward") or 0.0) for row in rows]
    info = {
        "overall": {
            "n_episodes": n_episodes,
            "n_success": n_success,
            "pc_success": 100.0 * n_success / n_episodes if n_episodes else 0.0,
            "avg_max_reward": sum(rewards) / len(rewards) if rewards else 0.0,
            "video_paths": video_paths,
            "elapsed_s": elapsed_s,
        },
        "per_task": [
            {
                "task": rows[0].get("task", "") if rows else "",
                "metrics": {"env_metrics": rows},
            }
        ],
        "per_group": {},
    }
    (run_dir / "eval_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


class _RolloutController:
    """Keep standard checkpoints on LeRobot's rollout engine."""

    def __init__(self, args, robot_config, task, shutdown):
        policy_config = PreTrainedConfig.from_pretrained(args.policy_path)
        policy_config.pretrained_path = args.policy_path
        self.task_inputs = checkpoint_task_inputs(
            Path(args.policy_path), policy_config, robot_config.env.make_env_kwargs, task
        )
        if self.task_inputs:
            # SimRobot checks the scene descriptor before constructing the inference engine.
            robot_config.env.make_env_kwargs["instruction_choices"] = list(TASKS)
        if args.replan_steps > 0 and policy_config.type == "act":
            policy_config.n_action_steps = args.replan_steps
        if args.temporal_ensemble is not None:
            policy_config.temporal_ensemble_coeff = args.temporal_ensemble

        cfg = RolloutConfig(
            robot=robot_config,
            policy=policy_config,
            strategy=BaseStrategyConfig(),
            fps=30,
            duration=0,
            task=task,
            device=_device(args.device),
            play_sounds=False,
            return_to_initial_position=False,
        )
        ctx = build_rollout_context(cfg, shutdown)
        if self.task_inputs:
            # send_next_action and the evaluation recording share this frame schema.
            ctx.data.dataset_features[OBS_ENV_STATE] = task_feature()
        strategy = create_strategy(cfg.strategy)
        strategy.setup(ctx)
        robot = ctx.hardware.robot_wrapper
        engine = strategy._require_engine()
        interpolator = strategy._require_interpolator()
        timer = CycleTimer(cfg.fps, interpolator.multiplier, records_data=False)

        self.ctx, self.strategy, self.engine = ctx, strategy, engine
        self.interpolator, self.timer = interpolator, timer
        self.robot, self.sim = robot, robot.inner
        self.features = ctx.data.dataset_features
        self.threads_per_camera = cfg.dataset.num_image_writer_threads_per_camera if cfg.dataset else 4

    def reset(self):
        self.strategy.reset_control_state()
        self.engine.resume()
        self.timer.restart()

    def step(self, obs):
        if self.task_inputs:
            # SimRobot flattens joints and cameras only. Match the scene's public instruction.
            if not np.array_equal(self.sim.latest.obs[OBS_ENV_STATE][0], list(self.task_inputs.values())):
                raise ValueError("Scene and policy instructions differ")
            obs = {**obs, **self.task_inputs}
        processed = self.strategy._process_observation_and_notify(self.ctx.processors, obs)
        return processed, send_next_action(processed, obs, self.ctx, self.interpolator, self.timer)

    def wait(self):
        self.timer.wait()

    def close(self):
        self.strategy.teardown(self.ctx)


class _GraspController:
    """Run the local feature adapter through SimRobot, retaining normal recordings."""

    threads_per_camera = 4

    def __init__(self, args, robot_config, task):
        import torch

        from .grasp_act import GraspACT
        from .keyboard_ee import SO101_MOTOR_NAMES

        kwargs = robot_config.env.make_env_kwargs
        if args.grasp_assist or kwargs.get("grasp_assist"):
            raise ValueError("抓球 ACT 仅支持关闭抓取辅助的仿真评测")
        if task not in ("grasp the red ball", "grasp the blue ball") or kwargs["instruction"] != task:
            raise ValueError("抓球 ACT 只支持抓取红球或蓝球")
        if kwargs["cameras"].get("up") != "top":
            raise ValueError("抓球 ACT 需要 up 顶视相机")
        kwargs["grasp_hold_seconds"] = max(4.0, float(kwargs.get("grasp_hold_seconds", 4.0)))
        self.target = "red_ball" if task == "grasp the red ball" else "blue_ball"
        self.names = [f"{motor}.pos" for motor in SO101_MOTOR_NAMES]
        torch.set_num_threads(1)
        self.policy = GraspACT(Path(args.policy_path), temporal_ensemble=args.temporal_ensemble)
        self.robot = self.sim = SimRobot(robot_config)
        self.features = {
            **hw_to_dataset_features(self.robot.observation_features, OBS_STR),
            **hw_to_dataset_features(self.robot.action_features, ACTION),
        }
        self.robot.connect()

    def reset(self):
        self.first = True

    def step(self, obs):
        joints = np.array([obs[name] for name in self.names], dtype=np.float32)
        if self.first:
            self.first = False
            self.visible = self.policy.reset(obs["up"], self.target)
        # A missing target leaves the arm in place. Never substitute a pose
        # from the simulator or a command from the demonstrator.
        command = self.policy.act(joints) if self.visible else joints
        sent = self.robot.send_action(dict(zip(self.names, command, strict=True)))
        return obs, {"action": sent}

    def wait(self):
        # SimRobot advances its fixed physics clock on each send_action.
        pass

    def close(self):
        self.robot.disconnect()


def run(args: argparse.Namespace) -> dict:
    import cv2

    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    videos_dir = run_dir / "videos"
    videos_dir.mkdir(parents=True, exist_ok=True)
    recordings_dir = run_dir / "recordings"
    recordings_dir.mkdir(parents=True, exist_ok=True)

    env_extra = json.loads(args.env_extra or "{}")
    set_seed(args.seed)
    task = args.task or str(env_extra.get("instruction") or "grasp the red ball")
    env_kwargs = sim_scene_kwargs(
        instruction=task,
        episode_length=args.max_episode_steps,
        action_smooth=args.action_smooth,
        grasp_assist=args.grasp_assist,
        extra=env_extra,
    )

    robot_config = create_robot_config(
        backend="sim",
        sim_env=args.env_hub_path,
        sim_task=task,
    )
    assert isinstance(robot_config, SimRobotConfig)
    robot_config.env.make_env_kwargs = env_kwargs

    shutdown = threading.Event()
    if (Path(args.policy_path) / "grasp_act.json").is_file():
        controller = _GraspController(args, robot_config, task)
    else:
        controller = _RolloutController(args, robot_config, task, shutdown)
    robot = controller.robot

    rows: list[dict] = []
    video_paths: list[str] = []
    started = time.perf_counter()
    try:
        for episode in range(args.n_episodes):
            logger.info("SimRobot eval episode %d/%d starting", episode + 1, args.n_episodes)
            episode_seed = (args.seed + episode) % 2**32
            set_seed(episode_seed)
            robot.start_episode(seed=episode_seed)
            controller.reset()

            dataset = LeRobotDataset.create(
                f"eval_recording_{episode}",
                fps=30,
                root=recordings_dir / f"env_{episode}",
                robot_type=robot.robot_type,
                features=controller.features,
                use_videos=True,
                streaming_encoding=True,
                batch_encoding_size=1,
                rgb_encoder=RGBEncoderConfig(vcodec="h264", preset="fast", crf=23),
                image_writer_processes=0,
                image_writer_threads=controller.threads_per_camera * len(robot.cameras),
            )
            video_path = videos_dir / f"episode_{episode}.mp4"
            writer = None
            frame_count = 0
            try:
                first_obs = robot.get_observation()
                first_view = _three_view_frame(first_obs)
                if first_view is not None:
                    height, width = first_view.shape[:2]
                    writer = cv2.VideoWriter(
                        str(video_path),
                        cv2.VideoWriter_fourcc(*"mp4v"),
                        30,
                        (width, height),
                    )
                    if not writer.isOpened():
                        logger.warning("Could not open video writer for %s", video_path)
                        writer.release()
                        writer = None

                while frame_count < args.max_episode_steps and not shutdown.is_set():
                    obs = first_obs if frame_count == 0 else robot.get_observation()
                    obs_processed, step = controller.step(obs)
                    if step is not None:
                        observation_frame = build_dataset_frame(
                            dataset.features, obs_processed, prefix=OBS_STR
                        )
                        action_frame = build_dataset_frame(dataset.features, step["action"], prefix=ACTION)
                        dataset.add_frame({**observation_frame, **action_frame, "task": task})
                        frame_count += 1
                        if writer is not None:
                            view = _three_view_frame(obs)
                            if view is not None:
                                writer.write(cv2.cvtColor(view, cv2.COLOR_RGB2BGR))
                    if controller.sim.episode_ended:
                        break
                    controller.wait()
            finally:
                if writer is not None:
                    writer.release()
                if frame_count > 0:
                    dataset.save_episode()
                else:
                    dataset.clear_episode_buffer()
                dataset.finalize()

            latest = controller.sim.latest
            metrics = {
                key: float(np.asarray(value).reshape(-1)[0])
                for key, value in (latest.metrics if latest is not None else {}).items()
            }
            row = {
                "episode": episode,
                "seed": episode_seed,
                "task": task,
                "success": bool(latest.is_success[0]) if latest is not None else False,
                "reward": float(latest.reward[0]) if latest is not None else 0.0,
                "steps": frame_count,
                **metrics,
            }
            rows.append(row)
            if video_path.is_file() and video_path.stat().st_size > 0:
                video_paths.append(str(video_path))
            logger.info(
                "SimRobot eval episode %d/%d done: success=%s steps=%d",
                episode + 1,
                args.n_episodes,
                row["success"],
                frame_count,
            )
            # Keep the existing progress parser and UI working.
            print(f"Stepping through eval batches: {episode + 1}/{args.n_episodes} [{episode + 1}/{args.n_episodes}]", flush=True)
    finally:
        shutdown.set()
        controller.close()

    return _write_eval_info(run_dir, rows, video_paths, time.perf_counter() - started)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    info = run(_parse_args())
    print(json.dumps(info["overall"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
