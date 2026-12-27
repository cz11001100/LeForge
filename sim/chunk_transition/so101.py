"""Optional transfer test on LeForge's local SO-101 red-ball scene."""

from __future__ import annotations

import os
import sys
from importlib import import_module
from pathlib import Path

import numpy as np

if sys.platform.startswith("linux"):
    os.environ.setdefault("MUJOCO_GL", "egl")

import torch
from lerobot.configs.policies import PreTrainedConfig
from lerobot.envs.utils import preprocess_observation
from lerobot.policies import make_pre_post_processors
from lerobot.policies.act.modeling_act import ACTPolicy

SO101Env = import_module("..so101-tabletop-mujoco.env", __package__).SO101Env


class _ReplanEnv(SO101Env):
    def _obs(self, world):
        # Images are expensive and only consumed at replan time.
        return {"agent_pos": world.joint_state()}

    def _goal_reached(self, world, lift):
        # The shared hold evaluator supersedes the scene's single-frame 5 cm goal.
        return False


class SO101Act:
    name = "so101_act"
    shapes = ("red_ball",)
    grip_unit = "percent"
    task = "grasp the red ball"

    def __init__(self, dt: float, checkpoint: Path, device: str):
        cfg = PreTrainedConfig.from_pretrained(
            checkpoint, cli_overrides=[f"--device={device}"]
        )
        if cfg.type != "act" or tuple(cfg.output_features["action"].shape) != (6,):
            raise ValueError(
                "Expected a local SO-101 ACT checkpoint with 5 joints and a gripper"
            )
        # The local checkpoint already includes the vision backbone.
        cfg.pretrained_backbone_weights = None
        self.policy = ACTPolicy.from_pretrained(
            checkpoint, config=cfg, strict=True, local_files_only=True
        )
        self.pre, self.post = make_pre_post_processors(
            policy_cfg=cfg,
            pretrained_path=str(checkpoint),
            preprocessor_overrides={"device_processor": {"device": cfg.device}},
        )
        self.cameras = [key.split(".")[-1] for key in cfg.image_features]
        _, height, width = next(iter(cfg.image_features.values())).shape
        self.env = _ReplanEnv(
            fps=round(1 / dt),
            episode_length=750,
            instruction=self.task,
            observation_height=height,
            observation_width=width,
            action_smooth=0,
            grasp_assist=False,
        )

    def reset(self, seed: int, shape: str) -> np.ndarray:
        torch.manual_seed(seed)
        self.policy.reset()
        self.pre.reset()
        self.post.reset()
        self.env.reset(seed=seed)
        self.world = self.env._ensure_world()
        self.offset = self.world.joint_offsets[:5]
        return self.world.data.qpos[self.world.qadr[:5]]

    @torch.inference_mode()
    def predict(
        self, step: int, observation: np.ndarray, horizon: int
    ) -> tuple[np.ndarray, np.ndarray]:
        state = self.world.joint_state()
        state[:5] = np.rad2deg(observation) - self.offset
        images = {key: self.env.render(key) for key in self.cameras}
        batch = preprocess_observation({"agent_pos": state, "pixels": images})
        batch["task"] = [self.task]
        prediction = self.policy.predict_action_chunk(self.pre(batch))
        actions = self.post(prediction)[0, :horizon].cpu().numpy()
        if len(actions) != horizon:
            raise ValueError(
                f"Checkpoint predicts only {len(actions)} steps, reduce --horizon"
            )
        return np.deg2rad(actions[:, :5] + self.offset), actions[:, 5]

    def step(
        self, target: np.ndarray, grip: float
    ) -> tuple[np.ndarray, np.ndarray, float, bool]:
        before = self.env._gripper_ball_contact_steps
        _, _, _, _, info = self.env.step(np.r_[np.rad2deg(target) - self.offset, grip])
        world = self.world
        sent = world.data.ctrl[world.actuators[:5]]
        actual = world.data.qpos[world.qadr[:5]]
        return sent, actual, info["lift"], self.env._gripper_ball_contact_steps > before

    def close(self) -> None:
        self.env.close()
