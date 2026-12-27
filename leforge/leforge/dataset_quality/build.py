"""Materialize an explicit review snapshot into a separate local LeRobot v3 dataset."""

from __future__ import annotations

import json
from contextlib import ExitStack, closing
from itertools import dropwhile
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from ..dataset_io.common import safe_repo_id
from ..datasets import _lerobot_cache_root
from .source import Source, embedded_rgb, revision


def _destination(target: str) -> Path:
    if safe_repo_id(target) != target:
        raise ValueError("请使用完整的本地数据集名称，如 local/demo-clean")
    dest = _lerobot_cache_root().resolve() / target
    if dest.parent.is_symlink() or (dest.parent / "meta/info.json").exists():
        raise ValueError("目标目录不能是符号链接或其他数据集的子目录")
    if dest.is_symlink() or dest.exists():
        raise FileExistsError(f"目标已存在，不能覆盖 {target}")
    return dest


def _features(src: Source) -> dict:
    from lerobot.utils.constants import DEFAULT_FEATURES

    if not src.fps.is_integer() or not {"action", "observation.state"} <= src.features.keys():
        raise ValueError("清洗需要整数帧率及 action、observation.state 特征")
    features = {}
    for key, spec in src.features.items():
        if key in DEFAULT_FEATURES:
            continue
        if spec["dtype"] == "language":
            raise ValueError(f"暂不支持保留语言事件列 {key}")
        feature = {**spec, "shape": tuple(spec["shape"])}
        if key in src.cameras:
            info = spec.get("info") or {}
            if (
                info.get("is_depth_map")
                or info.get("has_audio")
                or len(feature["shape"]) != 3
                or feature["shape"][-1] != 3
            ):
                raise ValueError(f"仅支持无音轨 RGB 相机 · {key}")
            # The new writer probes the actual codec and encoding parameters.
            feature["info"] = {}
        features[key] = feature
    return features


def _value(key, spec, value, offset):
    dtype = spec["dtype"]
    if dtype == "image":
        return embedded_rgb(value)
    if dtype == "string":
        return value
    array = np.atleast_1d(value)
    if not np.isfinite(array).all():
        raise ValueError(f"{key} 含非有限值")
    # Extra clock features share the original row timeline. Move all of them
    # by the same amount; don't erase relative sensor skew by zeroing each.
    if key.endswith((".timestamp", "_timestamp")):
        array = array - offset
    elif key.endswith((".timestamp_ns", "_timestamp_ns")):
        array = array - round(offset * 1e9)
    out = array.astype(dtype)
    if not np.isfinite(out).all() or (out.dtype.kind in "iub" and not np.array_equal(array, out)):
        raise ValueError(f"{key} 超出特征数据类型的范围")
    return out


def _write_clip(dataset, src, features, ep, start, stop):
    from lerobot.utils.constants import DEFAULT_FEATURES

    table = src.table(ep)
    extra = set(table.columns) - features.keys() - DEFAULT_FEATURES.keys()
    if extra:
        raise ValueError(f"数据列未在特征中声明，无法无损保留 {sorted(extra)}")
    if len(table) != src.rows[ep]["length"]:
        raise ValueError("数据行数与回合长度不符")
    rows = table.iloc[start:stop]
    frames = np.arange(start, stop)
    if not np.array_equal(rows["frame_index"], frames) or not np.array_equal(
        rows["index"], src.rows[ep]["dataset_from_index"] + frames
    ):
        raise ValueError("保留片段内帧号或全局索引异常")
    if not np.allclose(rows["timestamp"], frames / src.fps, atol=1e-3, rtol=0):
        raise ValueError("保留片段的时间戳不符合固定帧率")
    if not rows["task_index"].isin(src.tasks).all():
        raise ValueError("任务索引缺失或未知")
    # Decode shared video files in presentation order. Reject a skipped PTS
    # rather than associating the next successfully decoded frame with this row.
    with ExitStack() as stack:
        videos = {}
        for key, feature in features.items():
            if feature["dtype"] == "video":
                stream = stack.enter_context(closing(src.frames(ep, key)))
                videos[key] = dropwhile(lambda item: item[0] < start / src.fps - 1e-3, stream)
        for i in range(start, stop):
            frame = {"task": src.tasks[table["task_index"].iat[i]]}
            for key, spec in features.items():
                if key in videos:
                    decoded = next(videos[key], None)
                    if decoded is None or abs(decoded[0] - i / src.fps) > 1e-3:
                        raise ValueError(f"{key} 第 {i} 帧缺失或时间偏移")
                    frame[key] = decoded[1].to_ndarray(format="rgb24")
                else:
                    frame[key] = _value(key, spec, table[key].iat[i], start / src.fps)
            dataset.add_frame(frame)
        dataset.save_episode(parallel_encoding=False)


def _labels(src, root, clips):
    """Retain explicit failures and preserve unknown labels as null."""
    file = src.root / "meta/lelab_episode_labels.json"
    sidecar = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    labels = []
    for ep, _, _ in clips:
        label = sidecar.get(str(ep), src.rows[ep].get("success"))
        if label is None or (isinstance(label, float) and np.isnan(label)):
            labels.append(None)
        elif label in (0, 1):
            labels.append(bool(label))
        else:
            raise ValueError(f"第 {ep} 集的 success 标签无效")
    if any(label is not None for label in labels):
        for path in (root / "meta/episodes").glob("chunk-*/file-*.parquet"):
            table = pq.read_table(path, use_threads=False)
            values = [labels[i] for i in table["episode_index"].to_pylist()]
            pq.write_table(table.append_column("success", pa.array(values, type=pa.bool_())), path)


def _verify(root, lengths):
    import av

    result = Source(root)
    result.check_index()
    if (
        result.global_issues
        or any(result.issues.values())
        or [row["length"] for row in result.rows.values()] != lengths
    ):
        raise ValueError("清洗后的回合表或统计校验失败")
    # The encoder can drop a final frame even when all episode rows were
    # written. Check each shared output file once, without decoding it again.
    expected = {}
    for (ep, _), (path, _, _) in result.windows.items():
        expected[path] = expected.get(path, 0) + lengths[ep]
    for path, count in expected.items():
        with av.open(str(path)) as video:
            if video.streams.video[0].frames != count:
                raise ValueError(f"清洗后录像帧数不符 · {path.name}")


def materialize(src: Source, repo_id: str, version: int, marks: dict[str, dict], target: str) -> dict:
    """Build, validate and publish an independent training copy. Never modify the source."""
    dest = _destination(target)
    clips = sorted((int(ep), m["start"], m["stop"]) for ep, m in marks.items() if m["status"] == "keep")
    if not clips:
        raise ValueError("版本没有可保留的回合")
    if revision(src.root) != src.revision:
        raise ValueError("源数据已变化，请重新复核")
    src.check_index()
    for ep, start, stop in clips:
        if ep not in src.rows or not 0 <= start < stop <= src.rows[ep]["length"]:
            raise ValueError(f"第 {ep} 集裁剪区间无效")
        if src.issues[ep]:
            raise ValueError(f"第 {ep} 集结构无效 · {src.issues[ep][0]}")

    from lerobot.configs.video import RGBEncoderConfig
    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    features = _features(src)
    dest.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dest.parent, prefix=".quality-") as work:
        root = Path(work) / "dataset"
        dataset = LeRobotDataset.create(
            target,
            int(src.fps),
            features,
            root=root,
            robot_type=src.info.get("robot_type"),
            use_videos=any(spec["dtype"] == "video" for spec in features.values()),
            rgb_encoder=RGBEncoderConfig(vcodec="h264", crf=16, preset="veryfast"),
            encoder_threads=1,
        )
        try:
            for ep, start, stop in clips:
                try:
                    _write_clip(dataset, src, features, ep, start, stop)
                except Exception as exc:
                    raise ValueError(f"第 {ep} 集清洗失败 · {exc}") from exc
        finally:
            dataset.finalize()
        _labels(src, root, clips)
        manifest = {
            "source": repo_id,
            "revision": src.revision,
            "version": version,
            "episodes": [
                {"episode_index": index, "source_episode": ep, "start": start, "stop": stop}
                for index, (ep, start, stop) in enumerate(clips)
            ],
        }
        (root / "meta/leforge_quality.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        lengths = [stop - start for _, start, stop in clips]
        _verify(root, lengths)
        if revision(src.root) != src.revision:
            raise ValueError("生成期间源数据已变化，请重新复核")
        root.rename(_destination(target))
    return {"repo_id": target, "episodes": len(clips), "frames": sum(lengths)}
