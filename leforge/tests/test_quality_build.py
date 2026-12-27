"""Local-only quality copy tests with shared H.264 files and a temporary cache."""

import json

import numpy as np
import pandas as pd
import pytest

from leforge.dataset_quality.build import materialize
from leforge.dataset_quality.source import Source, revision

from . import test_dataset_quality
from .test_dataset_quality import CAM, REPO, SIDE, video

quality_root = test_dataset_quality.root

TARGET = "local/curated"
KEEP = {"status": "keep", "start": 1, "stop": 5, "note": "private"}
DATA = "data/chunk-000/file-000.parquet"


def test_crop_remaps_labels_and_video_and_recomputes_stats(quality_root, tmp_lerobot_home):
    root = quality_root
    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    before = revision(root)
    dest = tmp_lerobot_home / TARGET
    marks = {"1": {**KEEP, "start": 0, "stop": 3}, "0": KEEP}
    assert materialize(Source(root), REPO, 7, marks, TARGET) == {
        "repo_id": TARGET,
        "episodes": 2,
        "frames": 7,
    }
    assert revision(root) == before
    out = Source(dest)
    assert [row["success"] for row in out.rows.values()] == [False, True]
    assert [row["length"] for row in out.rows.values()] == [4, 3]
    assert out.tasks == {0: "pick"}
    assert out.table(0)["index"].to_list() == list(range(4))
    assert out.table(1)["index"].to_list() == [4, 5, 6]
    np.testing.assert_allclose(out.table(1)["timestamp"], [0, 0.1, 0.2])
    assert [row[0] for row in out.table(1)["action"]] == [6, 7, 8]
    stats = json.loads((dest / "meta/stats.json").read_text())
    assert stats["action"]["mean"][0] == pytest.approx(np.mean([1, 2, 3, 4, 6, 7, 8]))
    for cam in (CAM, SIDE):
        assert len(list(out.frames(0, cam))) == 4
        pixels = [frame.to_ndarray(format="rgb24").mean() for _, frame in out.frames(1, cam)]
        assert len(pixels) == 3 and pixels[0] < 8 and min(pixels[1:]) > 100
    training = LeRobotDataset(TARGET, root=dest, video_backend="pyav")
    assert len(training) == 7
    assert training.meta.episodes[0]["success"] is False
    assert training[4]["action"].tolist() == [6.0, 1.0]
    assert training[4][CAM].shape == (3, 32, 32)
    manifest = (dest / "meta/leforge_quality.json").read_text()
    assert "private" not in manifest
    assert json.loads(manifest)["episodes"][1] == {
        "episode_index": 1,
        "source_episode": 1,
        "start": 0,
        "stop": 3,
    }


def test_selected_only_and_custom_measurements(quality_root, tmp_lerobot_home):
    source = quality_root
    (source / "meta/lelab_episode_labels.json").write_text('{"1":false}')
    info = json.loads((source / "meta/info.json").read_text())
    info["features"]["action_timestamp_ns"] = {"dtype": "int64", "shape": [1], "names": None}
    (source / "meta/info.json").write_text(json.dumps(info))
    data = pd.read_parquet(source / DATA)
    data["action_timestamp_ns"] = data.frame_index * 100000000 + 8000000
    data.at[6, "action"] = [np.nan, 1.0]  # outside the retained interval
    data.to_parquet(source / DATA)
    before = revision(source)
    materialize(Source(source), REPO, 1, {"0": {**KEEP, "status": "pending"}, "1": KEEP}, TARGET)
    out = Source(tmp_lerobot_home / TARGET)
    assert list(out.rows) == [0] and not out.rows[0]["success"]
    assert out.table(0)["action_timestamp_ns"].to_list() == [8000000, 108000000, 208000000, 308000000]
    assert [row[0] for row in out.table(0)["action"]] == [7, 8, 9, 10]
    assert revision(source) == before


def test_corrupt_video_frame_prevents_publication(quality_root, tmp_lerobot_home):
    video(quality_root / f"videos/{SIDE}/chunk-000/file-000.mp4", [0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11])
    before = revision(quality_root)
    with pytest.raises(ValueError, match="第 2 帧"):
        materialize(Source(quality_root), REPO, 2, {"0": KEEP, "1": KEEP}, TARGET)
    assert not (tmp_lerobot_home / TARGET).exists()
    assert not list(tmp_lerobot_home.rglob(".quality-*"))
    assert revision(quality_root) == before


def test_reject_unsafe_existing_or_stale_targets(quality_root, tmp_lerobot_home, tmp_path):
    src = Source(quality_root)
    dest = tmp_lerobot_home / TARGET
    dest.mkdir(parents=True)
    (tmp_lerobot_home / "link").symlink_to(tmp_path, target_is_directory=True)
    for target in ("../test", "/test/x", "link/escape", TARGET, REPO):
        with pytest.raises((ValueError, FileExistsError)):
            materialize(src, REPO, 3, {"0": KEEP}, target)
    assert dest.is_dir() and not list(dest.iterdir())
    assert not (tmp_path / "escape").exists()
    with pytest.raises(ValueError, match="没有可保留"):
        materialize(src, REPO, 3, {"0": {**KEEP, "status": "exclude"}}, "local/ignored")
    (quality_root / "meta/stats.json").write_text("{}")
    with pytest.raises(ValueError, match="源数据"):
        materialize(src, REPO, 3, {"0": KEEP}, "local/new")
    assert not (tmp_lerobot_home / "local/new").exists()


def test_source_changed_during_build(quality_root, tmp_lerobot_home, monkeypatch):
    from leforge.dataset_quality import build

    src = Source(quality_root)
    checks = iter([src.revision, "new revision"])
    monkeypatch.setattr(build, "revision", lambda root: next(checks))
    with pytest.raises(ValueError, match="生成期间源数据已变化"):
        materialize(src, REPO, 10, {"1": KEEP}, TARGET)
    assert not (tmp_lerobot_home / TARGET).exists()
    assert not list(tmp_lerobot_home.rglob(".quality-*"))


def test_bad_values_in_range_fail_closed(quality_root, tmp_lerobot_home):
    data = pd.read_parquet(quality_root / DATA)
    data.at[2, "action"] = [np.inf, 1.0]
    data.to_parquet(quality_root / DATA)
    src = Source(quality_root)
    with pytest.raises(ValueError, match="action 含非有限值"):
        materialize(src, REPO, 11, {"0": KEEP}, TARGET)
    assert not (tmp_lerobot_home / TARGET).exists()
    assert revision(quality_root) == src.revision


def test_nonvisual_policy_and_per_frame_tasks(quality_root, tmp_lerobot_home):
    info = json.loads((quality_root / "meta/info.json").read_text())
    for camera in (CAM, SIDE):
        del info["features"][camera]
    info["features"]["action"].update(shape=[1], names=["grip"])
    (quality_root / "meta/info.json").write_text(json.dumps(info))
    pd.DataFrame({"task_index": [0, 1]}, index=pd.Index(["pick", "place"], name="task")).to_parquet(
        quality_root / "meta/tasks.parquet"
    )
    data = pd.read_parquet(quality_root / DATA)
    data["action"] = data["index"].astype(np.float32)
    data.loc[3:, "task_index"] = 1
    data.to_parquet(quality_root / DATA)
    materialize(Source(quality_root), REPO, 12, {"0": KEEP}, TARGET)
    out = Source(tmp_lerobot_home / TARGET)
    assert out.cameras == []
    table = out.table(0)
    assert table["action"].tolist() == [1.0, 2.0, 3.0, 4.0]
    assert [out.tasks[i] for i in table["task_index"]] == ["pick", "pick", "place", "place"]
