"""ROS1 bags and ROS2 SQLite/MCAP recordings with explicitly mapped topics."""

from collections import defaultdict
from pathlib import Path

import numpy as np

from .common import Episode, as_float_matrix, to_rgb_uint8
from .time_alignment import align

_SUFFIXES = {".bag", ".mcap", ".db3"}


def looks_like(path: Path) -> bool:
    if path.is_dir():
        return (path / "metadata.yaml").is_file()
    return path.suffix.lower() in _SUFFIXES


def _open(path):
    try:
        from rosbags.highlevel import AnyReader
        from rosbags.typesys import Stores, get_typestore
    except ImportError as exc:
        raise ValueError("导入 rosbag/MCAP 需要在 LeForge 环境安装 rosbags>=0.11,<0.12") from exc
    store = Stores.ROS1_NOETIC if path.suffix == ".bag" else Stores.ROS2_HUMBLE
    return AnyReader([path], default_typestore=get_typestore(store))


def inspect(path: Path) -> dict:
    with _open(path) as reader:
        fields = [
            {"key": conn.topic, "dtype": conn.msgtype, "shape": [conn.msgcount]}
            for conn in reader.connections
        ]
    return {
        "episode_count": 1,
        "fields": fields,
        "warnings": ["每个录制导入为一集，使用 bag 记录时间，需映射状态、动作和相机话题。"],
    }


def _image(message, msgtype):
    if msgtype == "sensor_msgs/msg/CompressedImage":
        return to_rgb_uint8(bytes(message.data))
    if msgtype != "sensor_msgs/msg/Image":
        raise ValueError(f"相机消息类型不支持 {msgtype}")
    encoding = message.encoding.lower()
    channels = {"mono8": 1, "rgb8": 3, "bgr8": 3, "rgba8": 4, "bgra8": 4}.get(encoding)
    if channels is None or message.step < message.width * channels:
        raise ValueError(f"不支持的图像编码或行宽 {encoding}")
    rows = np.asarray(message.data, dtype=np.uint8).reshape(message.height, message.step)
    image = rows[:, : message.width * channels].reshape(message.height, message.width, channels)
    if encoding in ("bgr8", "bgra8"):
        image = image[..., [2, 1, 0]]
    if channels == 1:
        image = np.repeat(image, 3, axis=2)
    return np.ascontiguousarray(image[..., :3])


def _vector(message, field):
    values = np.asarray(getattr(message, field, None), dtype=np.float32)
    if values.ndim != 1 or not len(values) or not np.isfinite(values).all():
        raise ValueError(f"ROS 消息字段 {field!r} 需要非空有限数值向量")
    return values


def iter_episodes(path, profile, fps, task):
    state_topic, action_topic = profile.state_key, profile.action_key
    cameras = profile.image_keys or {}
    if not state_topic or not action_topic or len({state_topic, action_topic, *cameras}) != len(cameras) + 2:
        raise ValueError("rosbag 需要不同的 state_key、action_key 和相机话题")
    state_field, action_field = profile.ros_state_field, profile.ros_action_field
    vector_fields = {state_topic: state_field, action_topic: action_field}
    topics = [*vector_fields, *cameras]
    stamps = {topic: [] for topic in topics}
    samples = defaultdict(list)
    names = {}
    with _open(path) as reader:
        connections = [conn for conn in reader.connections if conn.topic in topics]
        for conn, stamp, raw in reader.messages(connections=connections) if connections else ():
            message = reader.deserialize(raw, conn.msgtype)
            if conn.topic in cameras:
                sample = _image(message, conn.msgtype)
            else:
                sample = _vector(message, vector_fields[conn.topic])
                order = tuple(getattr(message, "name", ()))
                if names.setdefault(conn.topic, order) != order:
                    raise ValueError(f"{conn.topic} 的关节名称顺序在录制中变化")
            stamps[conn.topic].append(stamp)
            samples[conn.topic].append(sample)
    cadence = int(round(fps))
    index = align(stamps, cadence, profile.sync_tolerance_ms)
    yield Episode(
        index=0,
        state=as_float_matrix(np.stack(samples[state_topic])[index[state_topic]]),
        action=as_float_matrix(np.stack(samples[action_topic])[index[action_topic]]),
        images={name: [samples[topic][i] for i in index[topic]] for topic, name in cameras.items()},
        task=task,
        fps=cadence,
    )
