"""Read only the episode index and requested rows. Never open a Hub dataset."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from ..dataset_io.common import safe_repo_id, to_rgb_uint8
from ..datasets import _dataset_root_checked, _lerobot_cache_root, _load_episodes_meta


def local_root(repo_id: str) -> Path:
    # The original ID is also the key for reviews and snapshots. Reject aliases.
    qualified = repo_id if "/" in repo_id else f"local/{repo_id}"
    if safe_repo_id(qualified) != qualified:
        raise ValueError("请使用规范的数据集名称")
    root = _dataset_root_checked(repo_id)
    if root != _lerobot_cache_root().resolve() / repo_id:
        raise ValueError("请使用本地数据集名称")
    return root


def revision(root: Path) -> str:
    """Cheap change detector, including shared video and metadata shards."""
    digest = hashlib.sha256()
    for folder in ("meta", "data", "videos"):
        base = root / folder
        if base.is_symlink():
            raise ValueError("不支持链接目录")
        for path in sorted(base.rglob("*")):
            if path.is_symlink():
                raise ValueError("数据集内不支持符号链接")
            if path.is_file() and path.suffix in (".parquet", ".mp4", ".json", ".jsonl"):
                stat = path.stat()
                digest.update(f"{path.relative_to(root)}:{stat.st_size}:{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def shard(row, key, extension):
    chunk, file = int(row[f"{key}/chunk_index"]), int(row[f"{key}/file_index"])
    if min(chunk, file) < 0:
        raise ValueError("分片索引为负")
    return Path(key) / f"chunk-{chunk:03d}" / f"file-{file:03d}.{extension}"


def embedded_rgb(value):
    if isinstance(value, dict):
        value = value.get("bytes")
    if value is None:
        raise ValueError("缺少内嵌图像字节")
    return to_rgb_uint8(value)


class Source:
    def __init__(self, root: Path):
        self.root = root
        self.revision = revision(root)
        self.info = json.loads((root / "meta/info.json").read_text(encoding="utf-8"))
        if not str(self.info.get("codebase_version", "")).startswith("v3"):
            raise ValueError("逐集质检适用于本地 LeRobot v3 数据集")
        self.fps = float(self.info.get("fps", 0))
        if not math.isfinite(self.fps) or self.fps <= 0:
            raise ValueError("meta/info.json 帧率无效")
        self.features = self.info["features"]
        self.cameras = [k for k, v in self.features.items() if v["dtype"] in ("image", "video")]
        if any(not k or k in (".", "..") or "/" in k or "\\" in k for k in self.features):
            raise ValueError("特征名称不能包含路径")
        self.global_issues = []
        self.tasks = {}
        try:
            tasks = pd.read_parquet(root / "meta/tasks.parquet", use_threads=False)
            # LeRobot resolves each task by iloc[task_index], so order matters.
            if (
                not pd.api.types.is_integer_dtype(tasks.task_index)
                or tasks.task_index.isna().any()
                or not np.array_equal(tasks.task_index, np.arange(len(tasks)))
                or not tasks.index.is_unique
            ):
                self.global_issues.append("任务名重复或任务索引未按行从 0 连续排列")
            else:
                self.tasks = dict(enumerate(map(str, tasks.index)))
            if self.info.get("total_tasks", len(tasks)) != len(tasks):
                self.global_issues.append("任务总数与任务表不符")
        except (OSError, ValueError, AttributeError, TypeError):
            self.global_issues.append("任务表缺失或不可读")
        try:
            stats = json.loads((root / "meta/stats.json").read_text())
            for key in ("observation.state", "action"):
                shape = tuple(self.features.get(key, {}).get("shape", ()))
                if not shape or any(np.shape(stats.get(key, {}).get(k)) != shape for k in ("mean", "std")):
                    self.global_issues.append(f"{key} 归一化均值或标准差缺失、维度不符")
            if any(
                not np.isfinite(np.asarray(value, dtype=float)).all()
                for values in stats.values()
                for value in values.values()
            ):
                self.global_issues.append("归一化统计缺失或包含非有限值")
        except (OSError, ValueError, AttributeError, TypeError):
            self.global_issues.append("归一化统计缺失或不可读")
        rows = _load_episodes_meta(root)
        self.rows = {row["episode_index"]: row for row in rows}
        counts = Counter(row["episode_index"] for row in rows)
        self.issues = {ep: [] for ep in self.rows}
        if (
            not rows
            or sorted(counts) != list(range(len(rows)))
            or self.info.get("total_episodes") != len(rows)
        ):
            self.global_issues.append("回合索引缺失、重复或总数不匹配")
        offset = 0
        self.windows = {}
        previous = {}
        for ep, row in self.rows.items():
            issues = self.issues[ep]
            if counts[ep] > 1:
                issues.append("回合元数据重复")
            if row["length"] <= 0 or (row.get("dataset_from_index"), row.get("dataset_to_index")) != (
                offset,
                offset + row["length"],
            ):
                issues.append("回合长度或全局索引区间异常")
            offset += row["length"]
            try:
                if not (root / shard(row, "data", "parquet")).is_file():
                    issues.append("缺少数据分片")
            except (KeyError, ValueError, TypeError, OverflowError):
                issues.append("数据分片索引无效")
            for cam in self.cameras:
                if self.features[cam]["dtype"] != "video":
                    continue
                key = f"videos/{cam}"
                try:
                    path = root / shard(row, key, "mp4")
                    start = float(row[key + "/from_timestamp"])
                    end = float(row[key + "/to_timestamp"])
                    if not math.isfinite(end) or not 0 <= start < end:
                        raise ValueError
                except (KeyError, ValueError, TypeError, OverflowError):
                    issues.append(f"{cam} 视频索引或时间窗无效")
                    continue
                if not path.is_file():
                    issues.append(f"{cam} 缺少录像")
                if abs((end - start) * self.fps - row["length"]) > 0.5:
                    issues.append(f"{cam} 时间窗与回合长度不符")
                if abs(previous.get(path, 0) - start) * self.fps > 0.5:
                    issues.append(f"{cam} 同一录像内的时间窗重叠或有空隙")
                previous[path] = end
                self.windows[ep, cam] = path, start, end
        if offset != self.info.get("total_frames"):
            self.global_issues.append("总帧数与回合表不符")

    def check_index(self):
        """Cross-check file contents without loading action vectors or images."""
        lengths = Counter()
        offset = 0
        files = sorted(self.root.glob("data/chunk-*/file-*.parquet"))
        if not files:
            self.global_issues.append("缺少数据分片")
        for path in files:
            try:
                with pq.ParquetFile(path) as parquet:
                    if "episode_index" not in parquet.schema_arrow.names:
                        raise ValueError
                    table = parquet.read(columns=["episode_index", "index"], use_threads=False)
                    ids = table["episode_index"].to_numpy()
                    if ids.dtype.kind not in "iu":
                        raise ValueError
                    # Filtering by episode alone masks interleaved rows. Training
                    # slices contiguous global positions in the concatenated shards.
                    indices = table["index"].to_numpy() if "index" in table.column_names else None
                    if indices is None or indices.dtype.kind not in "iu":
                        bad_index = set(ids)
                    elif offset is not None:
                        bad_index = set(ids[indices != np.arange(offset, offset + len(ids))])
                    else:
                        bad_index = set()
                    groups = np.unique(ids, return_index=True, return_counts=True)
                    for ep, start, n in zip(*groups, strict=True):
                        ep = int(ep)
                        lengths[ep] += int(n)
                        if ep not in self.rows:
                            self.global_issues.append(f"第 {ep} 集有数据但缺少元数据")
                            continue
                        if (
                            not self.issues[ep]
                            and self.root / shard(self.rows[ep], "data", "parquet") != path
                        ):
                            self.issues[ep].append("分片指针与实际数据位置不符")
                        if not np.all(ids[start : start + n] == ep) or (
                            offset is not None and self.rows[ep].get("dataset_from_index") != offset + start
                        ):
                            self.issues[ep].append("回合行交错或实际起始行与回合表不符")
                        if ep in bad_index:
                            self.issues[ep].append("全局 index 缺失或与实际行号不符")
                    if offset is not None:
                        offset += len(ids)
            except (OSError, ValueError, TypeError):
                # Unknown shard size: avoid cascading offset errors in later shards.
                offset = None
                self.global_issues.append(f"{path.parent.name}/{path.name} 无法读取回合索引")
        for ep, row in self.rows.items():
            if row["length"] != lengths[ep]:
                self.issues[ep].append(f"元数据 {row['length']} 帧，实际 {lengths[ep]} 帧")

    def table(self, ep):
        path = self.root / shard(self.rows[ep], "data", "parquet")
        return pd.read_parquet(path, filters=[("episode_index", "=", ep)], use_threads=False)

    def frames(self, ep, cam, *, seek_frame=0):
        """Yield presentation times relative to this episode. Stop at the shared-file boundary."""
        import av

        path, start, end = self.windows[ep, cam]
        with av.open(str(path)) as container:
            stream = container.streams.video[0]
            stream.thread_count = 1
            seek_time = start + seek_frame / self.fps
            if seek_time:
                container.seek(int(seek_time / stream.time_base), stream=stream, backward=True)
            # Float32 episode boundaries may be slightly above the exact PTS.
            epsilon = 0.01 / self.fps
            for frame in container.decode(stream):
                if frame.pts is None:
                    raise ValueError("视频帧缺少 PTS")
                stamp = float(frame.time)
                if stamp < start - epsilon:
                    continue
                if stamp >= end - epsilon:
                    break
                yield stamp - start, frame
