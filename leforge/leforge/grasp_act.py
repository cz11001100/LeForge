"""SO-101 ACT adapter. Observations are the first RGB frame, time and live joints."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from .sim_ball_grasp import (
    PAN_ORIGIN,
    extended_reach,
    far_pair,
    locate_ball,
    locate_neighbor,
    neighbor_side,
    open_reach,
    relative_neighbor,
    visual_side,
)

ENV_DIM = 11


N_POSES = 5
POSE_DIM = N_POSES + 2


def tight_lateral_pair(xy, other, radius):
    """Use the short-reach ACT when the long-reach jaws would sweep sideways.

    For a 52 mm ball, up to 14 mm of surface separation and a neighbour
    within 30 degrees of either lateral axis can leave < 2.5 mm clearance.
    The short-reach grasp starts to drift at longer extension.
    """
    if other is None:
        return False
    reach, radial, lateral = relative_neighbor(xy, other)
    return (
        reach <= 0.330
        and np.hypot(radial, lateral) <= 2 * radius + 0.014
        and abs(lateral) >= np.sqrt(3) * abs(radial)
    )


def pair_features(xy, neighbor_xy, radius, *, extended=False):
    """RGB-only relative position in a frame that rotates with the base."""
    if neighbor_xy is None or not len(neighbor_xy):
        return None
    relative = relative_neighbor(xy, neighbor_xy)
    if extended:
        if not extended_reach(relative, radius):
            return None
        _, radial, lateral = relative
        distance = np.hypot(radial, lateral)
        if distance < 1e-6:
            raise ValueError("Invalid neighbour separation")
        return np.array([(distance - 0.086) / 0.03, radial / distance, lateral / distance], dtype=np.float32)
    if not far_pair(relative, radius):
        return None
    return np.array(
        [(relative[0] - 0.382) / 0.01, (relative[1] + 0.045) / 0.025, (relative[2] - 0.04) / 0.025],
        dtype=np.float32,
    )


def pose_features(side, pair, pose_id):
    """Express the wrist in a common direction and condition ACT on the approach."""
    extra = np.zeros(POSE_DIM, dtype=np.float32)
    if pose_id == 0 and pair is None:
        return side, extra
    if pair is None or not 1 <= pose_id <= N_POSES:
        raise ValueError("Inconsistent close-pair observation and pose")
    extra[pose_id - 1] = 1
    extra[N_POSES:] = 0.02 * pair[1:]
    return (1 if pose_id in (2, 3, 5) else -1), extra


def predict_pose(pair, layers):
    """Evaluate the small supervised pose classifier once at reset."""
    if pair is None:
        return 0
    value = pair
    for i, (weight, bias) in enumerate(layers):
        value = np.asarray(weight, dtype=np.float32) @ value + np.asarray(bias, dtype=np.float32)
        if i + 1 < len(layers):
            value = np.tanh(value)
    if value.shape != (N_POSES,) or not np.isfinite(value).all():
        raise ValueError("Invalid grasp pose classifier")
    return int(np.argmax(value)) + 1


def target_features(xy, steps, side=None, extra=None, *, motion_steps=192):
    """Represent yaw relative to the camera-derived bearing. No waypoint inputs."""
    dx, dy = np.asarray(xy) - PAN_ORIGIN
    bearing = -np.rad2deg(np.arctan2(dy, dx))
    distance = np.hypot(dx, dy)
    if not np.isfinite(distance) or distance < 1e-6:
        raise ValueError("Invalid visual target")
    # Bound the clock beyond the motion interval so a prolonged hold does
    # not extrapolate into an unseen part of the periodic encoding.
    if type(motion_steps) is not int or motion_steps < 1:
        raise ValueError("Invalid ACT motion duration")
    t = np.minimum(np.asarray(steps) / motion_steps, 1.0)
    angle = t[..., None] * (np.pi * np.arange(1, 5))
    radial = np.broadcast_to([(distance - 0.28) / 0.1, 1 / distance - 3.6], t.shape + (2,))
    features = np.concatenate((radial, t[..., None], np.cos(angle), np.sin(angle)), axis=-1)
    if side is not None:
        # If the other colour cannot be located, use the original approach.
        sign = np.full(t.shape + (1,), 1.0 if side > 0 else -1.0)
        features = np.concatenate((features, sign), axis=-1)
    if extra is not None:
        features = np.concatenate((features, np.broadcast_to(extra, t.shape + (POSE_DIM,))), axis=-1)
    return bearing, features.astype(np.float32)


CHECKPOINT_FILES = ("config.json", "model.safetensors", "grasp_act.json")


def checkpoint_hashes(path):
    return {name: hashlib.sha256((path / name).read_bytes()).hexdigest() for name in CHECKPOINT_FILES}


def validate_pair(specialist, ordinary, *, open_space=False, extended=False):
    """Use one calibrated RGB observation for both ACT checkpoints."""
    if (
        "pose_classifier" not in specialist
        or specialist.get("extended")
        or ("pose_classifier" in ordinary) != extended
        or bool(ordinary.get("extended")) != extended
        or (extended and open_space)
        or "ordinary_checkpoint" in ordinary
        or "open_space_checkpoint" in ordinary
        or "extended_checkpoint" in ordinary
        or bool(ordinary.get("open_space")) != open_space
        or not ordinary.get("neighbor_aware")
        or any(specialist[k] != ordinary[k] for k in ("radius_m", "fps", "camera"))
    ):
        raise ValueError("Incompatible grasp ACT checkpoints")


class GraspACT:
    """An offline LeRobot ACT checkpoint plus its observation/action transforms."""

    def __init__(self, path: Path, *, temporal_ensemble: float | None = None):
        from safetensors.torch import load_model

        from lerobot.policies.act.configuration_act import ACTConfig
        from lerobot.policies.act.modeling_act import ACTPolicy

        self.meta = json.loads((path / "grasp_act.json").read_text(encoding="utf-8"))
        self.ordinary = self.open_space = self.extended = None
        if self.meta.get("lateral_clearance") and "extended_checkpoint" not in self.meta:
            raise ValueError("Lateral routing requires the extended checkpoint")
        reach_roles = [k for k in ("open_space_checkpoint", "extended_checkpoint") if k in self.meta]
        if len(reach_roles) > 1 or (reach_roles and "ordinary_checkpoint" not in self.meta):
            raise ValueError("Expected one reach specialist and an ordinary checkpoint")
        for role in ("ordinary", "open_space", "extended"):
            key = f"{role}_checkpoint"
            if key not in self.meta:
                continue
            subdir = path / role
            if checkpoint_hashes(subdir) != self.meta[key]:
                raise ValueError(f"{role} grasp ACT checkpoint mismatch")
            child = json.loads((subdir / "grasp_act.json").read_text(encoding="utf-8"))
            validate_pair(self.meta, child, open_space=role == "open_space", extended=role == "extended")
            if not set(child["training_seeds"]).issubset(self.meta["training_seeds"]):
                raise ValueError(f"Missing {role} training seeds")
            setattr(self, role, GraspACT(subdir, temporal_ensemble=temporal_ensemble))
        config = ACTConfig.from_pretrained(path)
        expected = ENV_DIM + int(bool(self.meta.get("neighbor_aware")))
        if "pose_classifier" in self.meta:
            expected += POSE_DIM
            if not self.meta.get("neighbor_aware") or not self.meta["pose_classifier"]:
                raise ValueError("Missing grasp pose classifier or neighbor observations")
        if not config.env_state_feature or tuple(config.env_state_feature.shape) != (expected,):
            raise ValueError("ACT observation size does not match grasp_act.json")
        self.mean = np.array(self.meta["mean"], dtype=np.float32)
        self.scale = np.array(self.meta["scale"], dtype=np.float32)
        if (
            self.mean.shape != (6,)
            or self.scale.shape != (6,)
            or not np.isfinite([self.mean, self.scale]).all()
            or np.any(self.scale <= 0)
        ):
            raise ValueError("Invalid grasp ACT normalization")
        config.device = "cpu"
        if temporal_ensemble is not None:
            config.temporal_ensemble_coeff = temporal_ensemble
            config.n_action_steps = 1
        self.model = ACTPolicy(config)
        load_model(self.model, str(path / "model.safetensors"))
        self.model.eval()
        self.xy = None

    def reset(self, top_rgb, target):
        self.model.reset()
        self.step = 0
        xyz = locate_ball(top_rgb, target, self.meta["camera"], self.meta["radius_m"])
        self.xy = None if xyz is None else xyz[:2]
        self.side = self.pose_id = self.extra = self._selected = None
        self.branch = "main"
        if self.xy is not None and self.meta.get("neighbor_aware"):
            if "pose_classifier" not in self.meta:
                self.side = neighbor_side(
                    top_rgb, target, self.meta["camera"], self.meta["radius_m"], self.xy
                )
            else:
                other = locate_neighbor(top_rgb, target, self.meta["camera"], self.meta["radius_m"])
                self.side = visual_side(self.xy, other, self.meta["radius_m"])
                pair = pair_features(
                    self.xy, other, self.meta["radius_m"], extended=self.meta.get("extended", False)
                )
                use_short = self.meta.get("lateral_clearance") and tight_lateral_pair(
                    self.xy, other, self.meta["radius_m"]
                )
                if pair is None and self.extended is not None and not use_short:
                    pair = pair_features(self.xy, other, self.meta["radius_m"], extended=True)
                    if pair is not None:
                        self.branch = "extended"
                        self._selected = self.extended
                self.pose_id = predict_pose(pair, (self._selected or self).meta["pose_classifier"])
                if self.pose_id == 0 and self.ordinary is not None:
                    self.branch = (
                        "open_space"
                        if self.open_space is not None and open_reach(self.xy, other)
                        else "ordinary"
                    )
                    self._selected = getattr(self, self.branch)
                else:
                    self.side, self.extra = pose_features(self.side, pair, self.pose_id)
                if self._selected is not None:
                    self._selected.model.reset()
        return self.xy is not None

    def act(self, joints):
        import torch

        from lerobot.utils.constants import OBS_ENV_STATE, OBS_STATE

        if self.xy is None:
            raise RuntimeError("No visual target")
        # Choose one policy at reset and keep its normalization and action
        # history for the entire rollout. Never interpolate between policies.
        controller = self._selected or self
        yaw, features = target_features(
            self.xy,
            self.step,
            self.side,
            self.extra,
            motion_steps=controller.meta.get("motion_steps", 192),
        )
        state = np.asarray(joints, dtype=np.float32).copy()
        state[0] -= yaw
        roll_sign = -1 if self.side == 1 else 1
        state[4] *= roll_sign
        obs = {
            OBS_STATE: torch.from_numpy(((state - controller.mean) / controller.scale)[None]),
            OBS_ENV_STATE: torch.from_numpy(features[None]),
        }
        prediction = controller.model.select_action(obs)[0].numpy()
        action = prediction * controller.scale + controller.mean
        action[0] += yaw
        action[4] *= roll_sign
        self.step += 1
        return action
