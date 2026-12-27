"""Per-episode evidence. Quality warnings are never deletion or success labels."""

from __future__ import annotations

from itertools import combinations

import numpy as np
from pydantic import Field

from ..dataset_io.content_qc import image_quality
from ..dataset_io.profile import ContentChecks
from .source import Source, embedded_rgb


class Settings(ContentChecks):
    black_mean: float = Field(default=8, ge=0, le=255)
    blur_variance: float = Field(default=10, ge=0)
    image_stride: int = Field(default=10, ge=1, le=10000)
    state_jump: float | None = Field(default=None, gt=0)
    tolerance_ms: float = Field(default=15, gt=0, le=1000)


class Report:
    """Keep counts and first occurrence by check and stream, even on long frozen clips."""

    def __init__(self, settings: Settings):
        self.cfg = settings
        self.issues = {}
        self.cameras = {}
        self.clocks = {}
        self.offsets = []

    def flag(self, group, kind, detail, frame=0, camera=None, count=1):
        issue = self.issues.setdefault(
            (kind, camera),
            {
                "group": group,
                "kind": kind,
                "detail": detail,
                "frame": int(frame),
                "camera": camera,
                "count": 0,
            },
        )
        issue["count"] += int(count)

    def clock(self, key, stamps, camera=None):
        self.clocks[key] = stamps, camera
        bad = np.flatnonzero(~np.isfinite(stamps))
        if len(bad):
            self.flag("sync", f"invalid:{key}", f"{key} 时间戳无效", bad[0], camera, len(bad))
        backwards = np.flatnonzero(np.diff(stamps) <= 0)
        if len(backwards):
            self.flag(
                "sync", f"order:{key}", f"{key} 时间戳重复或倒退", backwards[0] + 1, camera, len(backwards)
            )

    def compare(self, left, right):
        a, cam_a = self.clocks[left]
        b, cam_b = self.clocks[right]
        size = min(len(a), len(b))
        delta = np.abs(a[:size] - b[:size]) * 1000
        values = delta[np.isfinite(delta)]
        if not len(values):
            return
        peak = float(values.max())
        self.offsets.append({"left": left, "right": right, "max_ms": round(peak, 3)})
        indices = np.flatnonzero(delta > self.cfg.tolerance_ms + 1e-6)
        if len(indices):
            self.flag(
                "sync",
                f"offset:{left}:{right}",
                f"{left} 与 {right} 最大偏差 {peak:.2f} ms",
                indices[0],
                cam_b or cam_a,
                len(indices),
            )

    def motion(self, table, key, feature, threshold, fps):
        if key not in table or not feature:
            self.flag("structure", f"missing:{key}", f"缺少 {key} 数据或特征定义")
            return
        width = int(np.prod(feature["shape"]))
        values = np.full((len(table), width), np.nan)
        for i, row in enumerate(table[key]):
            try:
                vector = np.asarray(row, dtype=float).reshape(-1)
                if len(vector) != width or not width:
                    raise ValueError
                values[i] = vector
                if not np.isfinite(vector).all():
                    self.flag("structure", f"nonfinite:{key}", f"{key} 含空值、NaN 或 Inf", i)
            except (ValueError, TypeError):
                self.flag("structure", f"shape:{key}", f"{key} 维度异常，预期 {width}", i)
        if len(values) < 2 or not width:
            return
        with np.errstate(invalid="ignore"):
            delta = np.abs(np.diff(values, axis=0))
        valid = np.isfinite(delta).all(axis=1)
        if not valid.any():
            return
        # Per-coordinate relative heuristic for mixed units. Allow manual thresholds in original units.
        if threshold is None:
            # Long stationary tails must not turn every normal move into a jump.
            limit = np.full(width, 1e-6)
            for j, axis in enumerate(delta[valid].T):
                moving = axis[axis > 1e-6]
                if len(moving) >= 3:
                    median = np.median(moving)
                    mad = np.median(np.abs(moving - median))
                    limit[j] = max(8 * median, median + 12 * mad)
                elif len(axis) < 4:
                    limit[j] = np.inf
        else:
            limit = np.full(width, threshold)
        jumps = np.flatnonzero(valid & (delta > limit).any(axis=1))
        if len(jumps):
            i = jumps[0]
            j = int(np.argmax(delta[i] / limit))
            names = feature.get("names")
            name = names[j] if isinstance(names, list) and j < len(names) else f"维度 {j}"
            self.flag(
                "motion",
                f"jump:{key}",
                f"{key} · {name} 相邻帧变化 {delta[i, j]:.4g}，阈值 {limit[j]:.4g}",
                i + 1,
                count=len(jumps),
            )
        run = 0
        for i, stationary in enumerate((delta == 0).all(axis=1)):
            run = run + 1 if stationary else 0
            if run == max(1, round(fps)):
                self.flag("motion", f"still:{key}", f"{key} 全部维度持续不变约 1 秒或更久", i + 1 - run)

    def image(self, rgb, cam, i, shape, previous):
        self.cameras[cam]["sampled"] += 1
        if tuple(shape) != rgb.shape:
            self.flag("structure", "resolution", f"图像尺寸 {rgb.shape} 与声明 {shape} 不符", i, cam)
        mean, variance = image_quality(rgb, self.cfg)
        if mean <= self.cfg.black_mean:
            self.flag("image", "black", f"画面过暗，均值 {mean:.1f}", i, cam)
        elif mean >= 250:
            self.flag("image", "white", f"画面过亮，均值 {mean:.1f}", i, cam)
        elif variance is not None and variance < self.cfg.blur_variance:
            self.flag("image", "blur", f"疑似模糊，拉普拉斯方差 {variance:.2f}", i, cam)
        if previous is not None and np.array_equal(rgb, previous):
            self.flag("image", "repeat", "与上一抽检画面完全相同", i, cam)

    def video(self, src, ep, cam, table):
        feature = src.features[cam]
        stats = self.cameras[cam] = {"decoded": 0, "sampled": 0}
        n = src.rows[ep]["length"]
        previous = None
        stamps = []
        first_gap = None
        position = 0
        try:
            video = feature["dtype"] == "video"
            frames = src.frames(ep, cam) if video else enumerate(table[cam])
            for i, (stamp, frame) in enumerate(frames):
                # The viewer seeks by episode-relative time. After a dropped
                # frame the decoder ordinal is no longer the frame to seek.
                position = round(stamp * src.fps) if video else i
                if position != i and first_gap is None:
                    first_gap = min(i, position)
                position = max(0, min(n - 1, position))
                if video:
                    stamps.append(stamp)
                rgb = None if video else embedded_rgb(frame)
                stats["decoded"] += 1
                if i % self.cfg.image_stride == 0 or position == n - 1:
                    if video:
                        rgb = frame.to_ndarray(format="rgb24")
                    self.image(rgb, cam, position, feature["shape"], previous)
                    previous = rgb
                position += 1
        except Exception as exc:
            self.flag(
                "structure", "decode", f"画面不可读 · {str(exc)[:160]}", max(0, min(n - 1, position)), cam
            )
        if stats["decoded"] != n:
            self.flag(
                "structure",
                "frame_count",
                f"预期 {n} 帧，解码 {stats['decoded']} 帧",
                max(0, min(n - 1, first_gap if first_gap is not None else stats["decoded"])),
                cam,
            )
        if stamps:
            self.clock(f"{cam} PTS", np.array(stamps), cam)

    def result(self):
        return {
            "settings": self.cfg.model_dump(),
            "issues": list(self.issues.values()),
            "cameras": self.cameras,
            "clocks": list(self.clocks),
            "offsets": self.offsets,
        }


def _column(table, key):
    return np.asarray([float(np.asarray(v).item()) if v is not None else np.nan for v in table[key]])


def scan(src: Source, ep: int, settings: Settings) -> dict:
    row = src.rows[ep]
    report = Report(settings)
    try:
        table = src.table(ep)
    except Exception as exc:
        report.flag("structure", "unreadable", f"数据分片不可读 · {str(exc)[:160]}")
        return report.result()
    n = len(table)
    if n != row["length"] or not n:
        report.flag("structure", "length", f"实际 {n} 行，声明 {row['length']} 帧")
    for key, expected in (
        ("frame_index", np.arange(n)),
        ("index", np.arange(n) + row.get("dataset_from_index", 0)),
    ):
        try:
            bad = np.flatnonzero(_column(table, key) != expected)
            if len(bad):
                report.flag("structure", key, f"{key} 断号、重复或顺序错误", bad[0], count=len(bad))
        except (KeyError, ValueError, TypeError):
            report.flag("structure", key, f"{key} 缺失或格式错误")
    if "task_index" not in table or not table["task_index"].isin(src.tasks).all():
        report.flag("structure", "task_index", "任务索引缺失或无法对应任务表")
    for key, threshold in (("action", settings.action_jump), ("observation.state", settings.state_jump)):
        report.motion(table, key, src.features.get(key), threshold, src.fps)
    report.clock("FPS", np.arange(n) / src.fps)
    if "timestamp" not in table:
        report.flag("sync", "missing_time", "缺少共用行时间戳，按 FPS 检查")
    keys = {"timestamp": None}
    for name in ["observation.state", "action", *src.cameras]:
        cam = name if name in src.cameras else None
        for prefix in dict.fromkeys([name, name.split(".")[-1]]):
            for sep in (".", "_"):
                keys[f"{prefix}{sep}timestamp"] = cam
                keys[f"{prefix}{sep}timestamp_ns"] = cam
    for key, cam in keys.items():
        if key in table:
            try:
                report.clock(key, _column(table, key) / (1e9 if key.endswith("_ns") else 1), cam)
            except (ValueError, TypeError):
                report.flag("sync", f"format:{key}", f"{key} 时间戳格式错误", camera=cam)
    for cam in src.cameras:
        report.video(src, ep, cam, table)
    for left, right in combinations(report.clocks, 2):
        if left == "FPS" and right != "timestamp" and "timestamp" in report.clocks:
            continue
        report.compare(left, right)
    return report.result()
