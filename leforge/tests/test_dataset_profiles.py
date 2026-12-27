"""Conversion contract tests with small local sources and the real v3 writer."""

import json

import h5py
import numpy as np
import pandas as pd
import pytest
from leforge.dataset_io import (
    FORMATS,
    ImportProfile,
    ImportRequest,
    common,
    hdf5_io,
    inspect_source,
    lerobot_v2_io,
    run_import_sync,
    zarr_io,
)
from leforge.dataset_io.common import Episode
from leforge.dataset_io.content_qc import ContentReport
from leforge.dataset_io.formats import READERS, read_episodes
from leforge.dataset_io.profile import ContentChecks


def sample(index=0):
    state = np.array([[3, np.pi / 2], [4, np.pi]], dtype=np.float32)
    return Episode(
        index=index,
        state=state,
        action=state.copy(),
        images={"front": [np.full((64, 64, 3), n, np.uint8) for n in (0, 110)]},
        task="pick",
    )


def custom_file(path, truncated=False):
    ep = sample()
    with h5py.File(path, "w") as f:
        f.attrs["fps"] = 25
        f["s/joints"] = ep.state
        f["cmd"] = ep.action[:1] if truncated else ep.action
        f["cams/top"] = np.stack(ep.images["front"])


def settings():
    return {
        "state_key": "s/joints",
        "action_key": "cmd",
        "image_keys": {"cams/top": "up"},
        "state_order": [1, 0],
        "action_order": [1, 0],
        "state_rad_to_deg": [0],
        "action_rad_to_deg": [0],
        "joint_names": ["pan", "gripper"],
        "content_qc": {"black_mean": 2, "blur_variance": 1, "action_jump": 80},
    }


def test_registry_matches_exported_capabilities():
    assert set(READERS) == {fmt["key"] for fmt in FORMATS if "import" in fmt["directions"]}


@pytest.mark.parametrize("preset", ["aloha_hdf5", "robomimic_hdf5", "zarr_diffusion_policy"])
def test_existing_layouts_keep_detection_and_support_remapping(tmp_path, preset):
    out = tmp_path / ("demo.h5" if preset == "robomimic_hdf5" else "source")
    if preset == "zarr_diffusion_policy":
        zarr_io.export_episodes(iter([sample()]), out, fps=30)
    else:
        hdf5_io.export_episodes(iter([sample()]), preset, out, fps=30, quality=95)
    result = inspect_source(out)
    assert result["preset"] == preset
    camera = result["summary"]["cameras"][0]["source"]
    profile = ImportProfile(image_keys={camera: "wrist"}, action_order=[1, 0])
    episode = next(read_episodes(out, preset, profile, 30, ""))
    assert list(episode.images) == ["wrist"]
    np.testing.assert_allclose(episode.action, sample().action[:, ::-1])


def test_v2_mapping_uses_full_source_keys(tmp_path, monkeypatch):
    (tmp_path / "meta").mkdir()
    key = "observation.images.front"
    info = {"codebase_version": "v2.1", "features": {key: {"dtype": "video"}}}
    (tmp_path / "meta/info.json").write_text(json.dumps(info))
    chunk = tmp_path / "data/chunk-000"
    chunk.mkdir(parents=True)
    pd.DataFrame({"action": [[1, 2]], "observation.state": [[3, 4]]}).to_parquet(
        chunk / "episode_000000.parquet"
    )
    monkeypatch.setattr(lerobot_v2_io, "_video_path_for", lambda *_: tmp_path / "front.mp4")
    monkeypatch.setattr(lerobot_v2_io, "_decode_video", lambda *_: sample().images["front"][:1])
    result = inspect_source(tmp_path, profile=ImportProfile(image_keys={key: "side"}))
    assert result["preset"] == "lerobot_v2"
    assert result["summary"]["mapped"]["cameras"] == ["side"]


@pytest.mark.parametrize(
    "bad",
    [
        {"action_order": [0, 0]},
        {"state_order": [0]},
        {"action_rad_to_deg": [2]},
        {"image_keys": {"a": "up", "b": "up"}},
        {"state_order": [True, False]},
        {"image_keys": {"cam": "../up"}},
        {"content_qc": {"image_stride": 0}},
        {"state_rad_to_deg": [-1]},
        {"unknown": True},
    ],
)
def test_bad_mappings_raise(bad):
    with pytest.raises(ValueError):
        ImportProfile(**bad).apply(sample())


def test_qc_counts_without_cross_episode_jumps_and_limits_samples():
    report = ContentReport(ContentChecks(action_jump=2, black_mean=5, image_stride=2))
    for i in range(25):
        ep = sample(i)
        ep.action += i * 100
        report.add(ep)
    assert report.counts == {"black": 25, "blur": 0, "action_jump": 0}
    assert report.action_pairs_checked == report.images_checked == 25
    assert len(report.samples) == 20


def test_web_preview_matches_import_and_preserves_source(tmp_path, client):
    path = tmp_path / "ep.h5"
    custom_file(path)
    original = path.read_bytes()
    raw = inspect_source(path)
    assert raw["preset"] == "custom_hdf5"
    assert {f["key"] for f in raw["summary"]["fields"]} == {"s/joints", "cmd", "cams/top"}
    response = client.post("/dataset-io/inspect", json={"path": str(path), "profile": settings()})
    assert response.status_code == 200, response.text
    mapped = response.json()["summary"]["mapped"]
    assert mapped["cameras"] == ["up"]
    np.testing.assert_allclose(mapped["first_state"], [90, 3])
    assert original == path.read_bytes()


def test_custom_import_uses_v3_writer_and_cleanup(tmp_path, monkeypatch):
    home = tmp_path / "cache"
    monkeypatch.setenv("HF_LEROBOT_HOME", str(home))
    monkeypatch.setattr(common, "lerobot_home", lambda: home)
    source = tmp_path / "source"
    source.mkdir()
    custom_file(source / "episode_1.h5")
    custom_file(source / "episode_2.h5")
    request = ImportRequest(
        source_path=str(source), preset="custom_hdf5", target_repo_id="test/ok", video=False, **settings()
    )
    progress = []
    result = run_import_sync(request, progress=lambda **step: progress.append(step["frames"]))
    assert progress == [2, 4]
    assert result["frames"] == 4
    report = json.loads((home / "test/ok/meta/leforge_import.json").read_text())
    assert report["profile"] == settings()
    assert report["content"] == result["qc"]["content"]
    assert report["content"]["counts"] == {"action_jump": 2, "black": 2, "blur": 2}
    assert not result["qc"]["ok"]
    frame = pd.read_parquet(next((home / "test/ok/data").glob("*/*.parquet"))).iloc[0]
    np.testing.assert_allclose(frame["action"], [90, 3])
    custom_file(source / "episode_2.h5", truncated=True)
    with pytest.raises(ValueError, match="帧数不一致"):
        run_import_sync(request.model_copy(update={"target_repo_id": "test/bad"}))
    assert not (home / "test/bad").exists()
    assert (home / "test/ok/meta/info.json").exists()
