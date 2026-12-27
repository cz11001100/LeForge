"""Align timestamped sensor streams to a constant-rate output timeline."""

import numpy as np


def align(timestamps: dict[str, list[int]], fps: int, tolerance_ms: float) -> dict[str, np.ndarray]:
    """Return nearest sample indices for each stream. Input clocks are integer nanoseconds."""
    if fps <= 0:
        raise ValueError("输出 FPS 必须为正整数")
    streams = {key: np.asarray(values, dtype=np.int64) for key, values in timestamps.items()}
    if any(len(values) == 0 or np.any(values[1:] <= values[:-1]) for values in streams.values()):
        raise ValueError("每条流至少需要一个样本，时间戳须严格递增")
    start = max(int(values[0]) for values in streams.values())
    end = min(int(values[-1]) for values in streams.values())
    if end < start:
        raise ValueError("各数据流之间没有重叠的录制时间")
    count = (end - start) * fps // 1_000_000_000 + 1
    # A clock/unit mismatch should fail before allocating a huge timeline.
    if count > 10_000_000:
        raise ValueError("时间轴过长，请核对纳秒单位或按回合切分源数据")
    grid = start + np.rint(np.arange(count) * (1_000_000_000 / fps)).astype(np.int64)
    result = {}
    for key, values in streams.items():
        right = np.searchsorted(values, grid).clip(0, len(values) - 1)
        left = np.maximum(right - 1, 0)
        indices = np.where(grid - values[left] <= values[right] - grid, left, right)
        distance = np.abs(grid - values[indices])
        missed = np.flatnonzero(distance > tolerance_ms * 1_000_000)
        if len(missed):
            frame = int(missed[0])
            raise ValueError(f"{key} 在输出第 {frame} 帧的时间偏差 {distance[frame] / 1e6:.2f} ms 超出容差")
        result[key] = indices
    return result
