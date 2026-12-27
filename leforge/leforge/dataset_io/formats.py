# Copyright 2026 The LeForge Authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""Format registry, detection and inspection for dataset import/export."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import hdf5_io, lerobot_v2_io, rlds_io, rosbag_io, video_io, zarr_io
from .common import Episode
from .profile import ImportProfile

FORMATS: list[dict[str, Any]] = [
    {
        "key": "aloha_hdf5",
        "label": "ALOHA / ACT HDF5",
        "kind": "hdf5",
        "directions": ["import", "export"],
        "description": (
            "ALOHA / ACT 常用的 HDF5 布局：每个 episode 一个 .hdf5 文件，"
            "包含 observations/qpos、action 和 observations/images/<相机>（JPEG 字节）。"
        ),
        "source_hint": "指向包含 episode_*.hdf5 的目录，或单个 ALOHA HDF5 文件",
        "output_hint": "输出目录，每个 episode 写一个 episode_XXXXXX.hdf5",
        "defaults": {"fps": 30, "task": ""},
    },
    {
        "key": "robomimic_hdf5",
        "label": "robomimic HDF5",
        "kind": "hdf5",
        "directions": ["import", "export"],
        "description": (
            "robomimic 风格的单个 HDF5：data/demo_*/obs 下保存图像与低维观测，"
            "actions 保存动作；导入时默认把低维 obs 拼成 observation.state。"
        ),
        "source_hint": "指向单个 .hdf5 文件（含 data/demo_* 分组）",
        "output_hint": "输出 .hdf5 文件路径",
        "defaults": {"fps": 20, "task": ""},
    },
    {
        "key": "custom_hdf5",
        "label": "自定义 HDF5",
        "kind": "hdf5",
        "directions": ["import"],
        "description": "每个文件一个 episode，按文件根目录下的完整路径映射 state、action 和相机。",
        "source_hint": "选择 .h5 / .hdf5 文件或目录，先检测字段再填写高级映射",
        "output_hint": "导入到本地 LeRobotDataset v3",
        "defaults": {"fps": 30, "task": ""},
    },
    {
        "key": "zarr_diffusion_policy",
        "label": "Zarr（Diffusion Policy）",
        "kind": "zarr",
        "directions": ["import", "export"],
        "description": (
            "Diffusion Policy / PushT 常用的 Zarr 布局：data/action、data/state、"
            "data/<相机> 为整段数组，meta/episode_ends 给出每集累计帧边界。"
        ),
        "source_hint": "指向 .zarr 目录（含 data/action 与 meta/episode_ends）",
        "output_hint": "输出 .zarr 目录",
        "defaults": {"fps": 10, "task": ""},
    },
    {
        "key": "rosbag",
        "label": "ROS bag / MCAP",
        "kind": "rosbag",
        "directions": ["import"],
        "description": "用 bag 记录时间对齐状态、动作和图像话题，每个录制一集。",
        "source_hint": "ROS1 .bag、ROS2 录制目录或 .mcap/.db3",
        "defaults": {"fps": 30},
    },
    {
        "key": "rlds",
        "label": "RLDS / TFDS",
        "kind": "rlds",
        "directions": ["import"],
        "description": "导入已准备好的本地 TFDS 目录，按 RLDS steps 划分回合。",
        "source_hint": "含 dataset_info.json 和 features.json 的版本目录",
        "defaults": {"fps": 10},
    },
    {
        "key": "video_with_actions",
        "label": "视频与动作时间轴",
        "kind": "video",
        "directions": ["import"],
        "description": "用时间戳将视频对齐到带状态和动作的 Parquet。",
        "source_hint": "video_dataset.json 所在目录或 *.video.json",
        "defaults": {"fps": 30},
    },
    {
        "key": "lerobot_v2",
        "label": "LeRobot v2 数据集",
        "kind": "lerobot_v2",
        "directions": ["import", "export"],
        "description": (
            "LeRobot v2.0 / v2.1 数据集：meta/info.json + data/chunk-*/*.parquet + "
            "videos/chunk-*/<相机>/episode_*.mp4，按字段映射导入为内部 v3。"
        ),
        "source_hint": "指向 v2 数据集根目录（含 meta/info.json，codebase_version=v2.x）",
        "output_hint": "尚不存在的 v2.1 输出目录，仅导出状态、动作、RGB 和任务",
        "defaults": {"fps": 30, "task": ""},
    },
]

_FORMAT_BY_KEY = {fmt["key"]: fmt for fmt in FORMATS}


def format_by_key(key: str) -> dict[str, Any]:
    try:
        return _FORMAT_BY_KEY[key]
    except KeyError as exc:
        raise ValueError(f"未知格式 {key!r}，可选：{', '.join(_FORMAT_BY_KEY)}") from exc


@dataclass(frozen=True)
class SourceAdapter:
    detect: Callable[[Path], bool]
    inspect: Callable[[Path], dict[str, Any]]
    read: Callable[[Path, ImportProfile, float, str], Iterator[Episode]]


def _hdf5_adapter(preset: str, detector: Callable[[Path], bool]) -> SourceAdapter:
    def detect(path: Path) -> bool:
        files = hdf5_io.list_hdf5_files(path)
        return bool(files) and detector(files[0])

    def read(path: Path, profile: ImportProfile, fps: float, task: str) -> Iterator[Episode]:
        mapping = hdf5_io.Hdf5Mapping(
            fps=fps,
            task=task or None,
            state_key=profile.state_key,
            action_key=profile.action_key,
            image_keys=profile.image_keys,
            joint_names=profile.joint_names,
        )
        return hdf5_io.iter_episodes(path, preset, mapping)

    return SourceAdapter(detect, lambda path: hdf5_io.inspect(path, preset), read)


def _array_reader(module):
    def read(path: Path, profile: ImportProfile, fps: float, task: str) -> Iterator[Episode]:
        return module.iter_episodes(
            path,
            mapping_state_key=profile.state_key,
            mapping_action_key=profile.action_key,
            image_keys=profile.image_keys,
        )

    return read


def _is_hdf5(path: Path) -> bool:
    return path.suffix.lower() in hdf5_io.HDF5_SUFFIXES and hdf5_io._h5py().is_hdf5(str(path))


# Specific layouts take priority over the generic HDF5 fallback. No adapter
# imports its optional storage library until it actually opens a source.
READERS = {
    "rosbag": SourceAdapter(rosbag_io.looks_like, rosbag_io.inspect, rosbag_io.iter_episodes),
    "rlds": SourceAdapter(rlds_io.looks_like, rlds_io.inspect, rlds_io.iter_episodes),
    "video_with_actions": SourceAdapter(video_io.looks_like, video_io.inspect, video_io.iter_episodes),
    "lerobot_v2": SourceAdapter(
        lerobot_v2_io.looks_like_lerobot_v2, lerobot_v2_io.inspect, _array_reader(lerobot_v2_io)
    ),
    "zarr_diffusion_policy": SourceAdapter(zarr_io.looks_like_zarr, zarr_io.inspect, _array_reader(zarr_io)),
    "robomimic_hdf5": _hdf5_adapter("robomimic_hdf5", hdf5_io.looks_like_robomimic_file),
    "aloha_hdf5": _hdf5_adapter("aloha_hdf5", hdf5_io.looks_like_aloha_file),
    "custom_hdf5": _hdf5_adapter("custom_hdf5", _is_hdf5),
}


def detect_format(path: str | Path) -> str | None:
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"路径不存在：{p}")
    return next((key for key, adapter in READERS.items() if adapter.detect(p)), None)


def read_episodes(
    path: Path, preset: str, profile: ImportProfile, fps: float, task: str
) -> Iterator[Episode]:
    for episode in READERS[preset].read(path, profile, fps, task):
        yield profile.apply(episode.cropped())


def inspect_source(
    path: str | Path,
    preset: str | None = None,
    profile: ImportProfile | None = None,
    fps: float | None = None,
) -> dict[str, Any]:
    """Detect (when needed) and summarize a source dataset.

    The result is what the UI shows before the user commits to a conversion:
    episode count, camera keys, state/action dimensions, fps and warnings.
    """
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"路径不存在：{p}")

    detected = preset or detect_format(p)
    if not detected:
        raise ValueError("无法自动识别数据源，请检查路径或显式选择支持的格式")

    fmt = format_by_key(detected)
    summary = READERS[detected].inspect(p)
    if profile is not None:
        fps = fps or summary.get("fps") or fmt["defaults"]["fps"]
        episodes = read_episodes(p, detected, profile, fps, "")
        try:
            first = next(episodes, None)
            if first is None or not first.length:
                raise ValueError("首集没有任何帧")
            summary["mapped"] = {
                "frames": first.length,
                "state_dim": first.state.shape[1],
                "action_dim": first.action.shape[1],
                "cameras": list(first.images),
                "first_state": first.state[0].tolist(),
                "first_action": first.action[0].tolist(),
            }
        finally:
            episodes.close()

    return {
        "path": str(p),
        "preset": detected,
        "label": fmt["label"],
        "kind": fmt["kind"],
        "detected": preset is None,
        "summary": summary,
    }
