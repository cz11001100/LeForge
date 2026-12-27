"""Import videos paired with measured, timestamped state and action arrays."""

import json
from pathlib import Path

import numpy as np

from .common import Episode, as_float_matrix
from .time_alignment import align

MANIFEST = "video_dataset.json"


def looks_like(path: Path) -> bool:
    return (path / MANIFEST).is_file() if path.is_dir() else path.name.endswith(".video.json")


def _manifest(path):
    file = path / MANIFEST if path.is_dir() else path
    value = json.loads(file.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict) or not isinstance(value.get("episodes"), list) or not value["episodes"]:
        raise ValueError("视频清单需要非空的 episodes 数组")
    return file.parent.resolve(), value


def _relative(root, value):
    path = (root / value).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"清单引用必须指向清单目录内的文件 {value!r}")
    return path


def inspect(path: Path) -> dict:
    _, spec = _manifest(path)
    first = spec["episodes"][0]
    cameras = first.get("videos") or {}
    return {
        "episode_count": len(spec["episodes"]),
        "fps": spec.get("fps"),
        "fields": [{"key": name, "shape": [], "dtype": "video"} for name in cameras],
        "warnings": ["每集需要带 timestamp_ns、state、action 的 Parquet。视频使用实际帧时间戳。"],
    }


def _video(path, start_ns):
    import av

    frames, times = [], []
    with av.open(str(path)) as container:
        for frame in container.decode(video=0):
            if frame.pts is None or frame.time_base is None:
                raise ValueError(f"视频缺少时间戳 {path.name}")
            time_ns = round(frame.pts * frame.time_base * 1_000_000_000)
            times.append(time_ns)
            frames.append(frame.to_ndarray(format="rgb24"))
    if not times:
        raise ValueError(f"视频没有可解码帧 {path.name}")
    return frames, [start_ns + stamp - times[0] for stamp in times]


def iter_episodes(path, profile, fps, task):
    import pandas as pd

    root, spec = _manifest(path)
    for index, item in enumerate(spec["episodes"]):
        data = pd.read_parquet(_relative(root, item["table"]))
        stamps = data["timestamp_ns"].to_numpy()
        if stamps.dtype.kind not in "iu":
            raise ValueError("timestamp_ns 必须是整型纳秒时间")
        state = as_float_matrix(np.stack(data[profile.state_key or "state"]))
        action = as_float_matrix(np.stack(data[profile.action_key or "action"]))
        timelines = {"table": stamps}
        streams = {}
        sources = item.get("videos") or {}
        cameras = profile.image_keys or {key: key for key in sources}
        if not cameras:
            raise ValueError("每集至少需要一路视频")
        for src, name in cameras.items():
            if name == "table":
                raise ValueError("相机名 table 保留给状态和动作流")
            video = sources[src]
            start = video["start_ns"]
            if type(start) is not int:
                raise ValueError("start_ns 必须是整数纳秒，与 Parquet 使用同一时钟")
            streams[name], timelines[name] = _video(_relative(root, video["path"]), start)
        cadence = int(round(fps))
        indices = align(timelines, cadence, profile.sync_tolerance_ms)
        images = {name: [frames[i] for i in indices[name]] for name, frames in streams.items()}
        yield Episode(
            index,
            state[indices["table"]],
            action[indices["table"]],
            images,
            task or item.get("task", ""),
            cadence,
        )
