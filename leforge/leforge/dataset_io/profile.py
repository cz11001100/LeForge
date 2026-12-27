"""Reusable import settings. Adapters resolve source keys before column mapping."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from .common import Episode, sanitize_name


class ContentChecks(BaseModel):
    """All thresholds are opt-in. Action differences are in the output units."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    black_mean: float | None = Field(default=None, ge=0, le=255)
    blur_variance: float | None = Field(default=None, ge=0)
    action_jump: float | None = Field(default=None, gt=0)
    image_stride: int = Field(default=1, ge=1)


class ImportProfile(BaseModel):
    """Shared by JSON files, the CLI and the existing flat HTTP request."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    state_key: str | None = None
    action_key: str | None = None
    image_keys: dict[str, str] | None = None
    joint_names: list[str] | None = None
    state_order: list[StrictInt] | None = None
    action_order: list[StrictInt] | None = None
    state_rad_to_deg: list[StrictInt] = Field(default_factory=list)
    action_rad_to_deg: list[StrictInt] = Field(default_factory=list)
    content_qc: ContentChecks | None = None
    sync_tolerance_ms: float = Field(default=25, gt=0)
    ros_state_field: str = "position"
    ros_action_field: str = "position"
    tfds_split: str | None = None

    @field_validator("image_keys")
    @classmethod
    def validate_cameras(cls, keys):
        if keys:
            if len(set(keys.values())) != len(keys):
                raise ValueError("相机目标名称重复")
            if any(not key.strip() or sanitize_name(name) != name for key, name in keys.items()):
                raise ValueError("相机源路径不能为空，目标名称仅支持字母、数字、点、下划线和连字符")
        return keys

    @field_validator("joint_names")
    @classmethod
    def validate_names(cls, names):
        if names is not None and (
            not names or any(not n.strip() for n in names) or len(set(names)) != len(names)
        ):
            raise ValueError("关节名不能为空或重复")
        return names

    def apply(self, episode: Episode) -> Episode:
        def transform(matrix, order, angles, key):
            width = matrix.shape[1]
            if order is not None:
                if sorted(order) != list(range(width)):
                    raise ValueError(
                        f"第 {episode.index} 集 {key}_order 必须是不重复的 0 到 {width - 1} 全排列"
                    )
                matrix = np.ascontiguousarray(matrix[:, order])
            if angles:
                if len(set(angles)) != len(angles) or min(angles) < 0 or max(angles) >= width:
                    raise ValueError(f"{key}_rad_to_deg 的列号重复或超出范围")
                matrix = matrix.copy()
                matrix[:, angles] = np.rad2deg(matrix[:, angles])
            if not np.isfinite(matrix).all():
                raise ValueError(f"第 {episode.index} 集 {key} 存在 NaN 或 Inf")
            return matrix

        if self.joint_names and len(self.joint_names) not in (
            episode.state.shape[1],
            episode.action.shape[1],
        ):
            raise ValueError("关节名数量与 state 和 action 维度均不匹配")
        return replace(
            episode,
            state=transform(episode.state, self.state_order, self.state_rad_to_deg, "state"),
            action=transform(episode.action, self.action_order, self.action_rad_to_deg, "action"),
            state_names=self._output_names(episode.state_names, self.state_order, episode.state.shape[1]),
            action_names=self._output_names(episode.action_names, self.action_order, episode.action.shape[1]),
        )

    @staticmethod
    def _output_names(names, order, width):
        if not isinstance(names, list) or len(names) != width or not all(isinstance(n, str) for n in names):
            return None
        return names if order is None else [names[index] for index in order]
