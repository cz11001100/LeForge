"""Write the supported LeRobot v3 features in v2.1 per-episode layout."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .common import jsonable, sanitize_name

DATA = "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"
VIDEO = "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"
CHUNKS_SIZE = 1000


def write_video(path, images, fps, quality):
    import av

    path.parent.mkdir(parents=True, exist_ok=True)
    h, w = images[0].shape[:2]
    if h % 2 or w % 2:
        raise ValueError("v2.1 H.264 视频需要偶数宽高")
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libx264", rate=fps)
        stream.height, stream.width, stream.pix_fmt = h, w, "yuv420p"
        stream.options = {"crf": str(round((100 - quality) * 0.4 + 12))}
        for image in images:
            frame = av.VideoFrame.from_ndarray(image, format="rgb24")
            out.mux(stream.encode(frame))
        out.mux(stream.encode())


def export_episodes(episodes, out: Path, *, fps: int, quality: int, features: dict, robot_type: str | None):
    import pandas as pd

    from lerobot.datasets.compute_stats import aggregate_stats, get_feature_stats

    if out.exists():
        raise FileExistsError(f"v2.1 导出需要尚不存在的目录 {out}")
    with TemporaryDirectory(prefix=".leforge-v2-", dir=out.parent) as raw:
        stage = Path(raw) / "dataset"
        meta = stage / "meta"
        meta.mkdir(parents=True)
        tasks, count, frames, videos = {}, 0, 0, 0
        used_features = {}
        summary_stats = None
        with (
            (meta / "episodes.jsonl").open("w", encoding="utf-8") as manifest,
            (meta / "episodes_stats.jsonl").open("w", encoding="utf-8") as stats_file,
        ):
            for episode in episodes:
                n = episode.length
                if not n:
                    raise ValueError(f"第 {episode.index} 集为空")
                params = {"episode_chunk": count // CHUNKS_SIZE, "episode_index": count}
                prompts = episode.frame_tasks or [episode.task] * n
                indices = [tasks.setdefault(prompt, len(tasks)) for prompt in prompts]
                values = {
                    "timestamp": np.arange(n, dtype=np.float32) / fps,
                    "episode_index": np.full(n, count, dtype=np.int64),
                    "frame_index": np.arange(n, dtype=np.int64),
                    "index": np.arange(frames, frames + n, dtype=np.int64),
                    "task_index": np.asarray(indices, dtype=np.int64),
                    "observation.state": episode.state,
                    "action": episode.action,
                }
                stats = {}
                for key, value in values.items():
                    stats[key] = get_feature_stats(value, axis=0, keepdims=value.ndim == 1, quantile_list=[])
                    used_features[key] = {
                        "shape": list(value.shape[1:] or (1,)),
                        "dtype": str(value.dtype),
                        "names": features.get(key, {}).get("names"),
                    }
                data_path = stage / DATA.format(**params)
                data_path.parent.mkdir(parents=True, exist_ok=True)
                pd.DataFrame({key: list(value) for key, value in values.items()}).to_parquet(
                    data_path, index=False
                )
                for name, images in episode.images.items():
                    if sanitize_name(name) != name:
                        raise ValueError(f"相机名无效 {name!r}")
                    key = "observation.images." + name
                    write_video(stage / VIDEO.format(**params, video_key=key), images, fps, quality)
                    h, w, channels = images[0].shape
                    used_features[key] = {
                        "dtype": "video",
                        "shape": [h, w, channels],
                        "names": ["height", "width", "channels"],
                        "info": {
                            "video.height": h,
                            "video.width": w,
                            "video.channels": channels,
                            "video.fps": fps,
                            "video.codec": "h264",
                            "video.pix_fmt": "yuv420p",
                            "video.is_depth_map": False,
                            "has_audio": False,
                        },
                    }
                    # Sample at most 32 frames for image normalization statistics.
                    sample = np.stack([images[i] for i in np.linspace(0, n - 1, min(n, 32), dtype=int)])
                    moments = get_feature_stats(
                        sample.transpose(0, 3, 1, 2), axis=(0, 2, 3), keepdims=True, quantile_list=[]
                    )
                    stats[key] = {
                        k: (v / 255).reshape(channels, 1, 1) for k, v in moments.items() if k != "count"
                    }
                    stats[key]["count"] = np.array([n])
                    videos += 1
                manifest.write(
                    json.dumps(
                        {
                            "episode_index": count,
                            "length": n,
                            "tasks": list(dict.fromkeys(prompts)),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                stats_file.write(json.dumps({"episode_index": count, "stats": jsonable(stats)}) + "\n")
                summary_stats = (
                    aggregate_stats([summary_stats, stats]) if summary_stats is not None else stats
                )
                frames += n
                count += 1
        if not count:
            raise ValueError("没有可导出的 episode")
        with (meta / "tasks.jsonl").open("w", encoding="utf-8") as stream:
            for prompt, index in tasks.items():
                stream.write(json.dumps({"task_index": index, "task": prompt}, ensure_ascii=False) + "\n")
        info = {
            "codebase_version": "v2.1",
            "fps": fps,
            "robot_type": robot_type,
            "features": used_features,
            "total_episodes": count,
            "total_frames": frames,
            "total_tasks": len(tasks),
            "total_videos": videos,
            "total_chunks": (count + CHUNKS_SIZE - 1) // CHUNKS_SIZE,
            "chunks_size": CHUNKS_SIZE,
            "data_path": DATA,
            "video_path": VIDEO if videos else None,
            "splits": {"train": f"0:{count}"},
        }
        (meta / "info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        (meta / "stats.json").write_text(json.dumps(jsonable(summary_stats)), encoding="utf-8")
        stage.rename(out)
    return {"path": str(out), "episodes": count, "frames": frames}


def verify(path: Path) -> dict:
    import av
    import pyarrow.parquet as pq

    info = json.loads((path / "meta/info.json").read_text(encoding="utf-8"))
    manifest = (path / "meta/episodes.jsonl").read_text(encoding="utf-8").splitlines()
    frames = 0
    errors = []
    for index, line in enumerate(manifest):
        episode = json.loads(line)
        params = {"episode_index": index, "episode_chunk": index // info["chunks_size"]}
        try:
            actual = pq.read_metadata(path / DATA.format(**params)).num_rows
            if episode["episode_index"] != index or episode["length"] != actual:
                raise ValueError("Parquet 帧数和回合元数据不符")
            frames += actual
            for key, feature in info["features"].items():
                if feature["dtype"] != "video":
                    continue
                with av.open(str(path / VIDEO.format(**params, video_key=key))) as video:
                    stream = video.streams.video[0]
                    n = stream.frames or sum(1 for _ in video.decode(stream))
                    if n != actual:
                        raise ValueError(f"相机 {key} 共 {n} 帧，预期 {actual}")
        except (OSError, ValueError) as exc:
            errors.append(f"第 {index} 集 {exc}")
    ok = not errors and len(manifest) == info["total_episodes"] and frames == info["total_frames"]
    return {
        "ok": ok,
        "checks": [
            {
                "name": "v2.1 回读",
                "ok": ok,
                "detail": "；".join(errors[:10]) if errors else f"{len(manifest)} 集，{frames} 帧",
            }
        ],
    }
