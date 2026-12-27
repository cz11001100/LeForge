"""Tiny shared-shard fixtures. All writes are confined to pytest's temp cache."""

import json

import av
import numpy as np
import pandas as pd
import pytest

from leforge.dataset_quality.checks import Settings, scan
from leforge.dataset_quality.source import Source, local_root

CAM = "observation.images.up"
SIDE = "observation.images.side"
REPO = "user/demo"


def video(path, pts=range(12), black=6):
    path.parent.mkdir(exist_ok=True, parents=True)
    with av.open(str(path), "w") as output:
        stream = output.add_stream("libx264", rate=10)
        stream.thread_count = 1
        stream.width = stream.height = 32
        stream.pix_fmt = "yuv420p"
        for i in pts:
            rgb = np.full((32, 32, 3), 0 if i == black else 128, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(rgb, format="rgb24")
            frame.pts = i
            output.mux(stream.encode(frame))
        output.mux(stream.encode())


@pytest.fixture
def root(tmp_lerobot_home):
    path = tmp_lerobot_home / REPO
    (path / "meta").mkdir(parents=True)
    (path / "data/chunk-000").mkdir(parents=True)
    vector = {"dtype": "float32", "shape": [2], "names": ["j0", "j1"]}
    camera = {"dtype": "video", "shape": [32, 32, 3], "names": ["height", "width", "channels"]}
    features = {"action": vector, "observation.state": vector, CAM: camera, SIDE: camera}
    info = {
        "codebase_version": "v3.0",
        "features": features,
        "fps": 10,
        "total_frames": 12,
        "total_episodes": 2,
    }
    (path / "meta/info.json").write_text(json.dumps(info))
    (path / "meta/stats.json").write_text(
        json.dumps(
            {
                "action": {"mean": [5.5, 1], "std": [3.45, 0]},
                "observation.state": {"mean": [2, 5.5], "std": [0, 3.45]},
            }
        )
    )
    pd.DataFrame({"task_index": [0]}, index=pd.Index(["pick"], name="task")).to_parquet(
        path / "meta/tasks.parquet"
    )
    rows = []
    for ep in range(2):
        row = {
            "episode_index": ep,
            "length": 6,
            "dataset_from_index": ep * 6,
            "dataset_to_index": ep * 6 + 6,
            "data/chunk_index": 0,
            "data/file_index": 0,
            "tasks": ["pick"],
            "success": bool(ep),
        }
        for cam in (CAM, SIDE):
            prefix = f"videos/{cam}/"
            row.update(
                {
                    prefix + "chunk_index": 0,
                    prefix + "file_index": 0,
                    prefix + "from_timestamp": ep * 0.6,
                    prefix + "to_timestamp": (ep + 1) * 0.6,
                }
            )
        rows.append(row)
    (path / "meta/episodes.jsonl").write_text("\n".join(map(json.dumps, rows)))
    data = pd.DataFrame(
        [
            {
                "index": i,
                "frame_index": i % 6,
                "episode_index": i // 6,
                "task_index": 0,
                "timestamp": (i % 6) / 10,
                "action": [float(i), 1.0],
                "observation.state": [2.0, float(i)],
            }
            for i in range(12)
        ]
    )
    data.to_parquet(path / "data/chunk-000/file-000.parquet")
    for cam in (CAM, SIDE):
        video(path / f"videos/{cam}/chunk-000/file-000.mp4")
    return path


def test_shared_video_and_image_checks(root):
    src = Source(local_root(REPO))
    src.check_index()
    assert not src.global_issues and not any(src.issues.values())
    first, second = [scan(src, ep, Settings(image_stride=2)) for ep in range(2)]
    assert not any(i["kind"] == "black" for i in first["issues"])
    assert second["cameras"][CAM] == {"decoded": 6, "sampled": 4}
    assert {i["kind"] for i in second["issues"]} == {"black", "blur", "repeat"}
    assert all(i["frame"] == 0 for i in second["issues"] if i["kind"] == "black")
    assert len(second["offsets"]) == 4 and all(p["max_ms"] == 0 for p in second["offsets"])
    json.dumps(second, allow_nan=False)


def test_bad_rows_and_clock_evidence(root):
    path = root / "data/chunk-000/file-000.parquet"
    data = pd.read_parquet(path)
    data.loc[1, "frame_index"] = 0
    data.loc[2, "timestamp"] = 0
    data.at[3, "action"] = [40.0, 0]
    data.at[4, "observation.state"] = [np.nan, 1.0]
    data.at[5, "observation.state"] = [1.0]
    data["state_timestamp"] = np.arange(12) % 6 / 10
    data["action_timestamp_ns"] = (np.arange(12) % 6) * 100000000 + 25000000
    data.to_parquet(path)
    report = scan(Source(root), 0, Settings(action_jump=5))
    issues = {i["kind"]: i["frame"] for i in report["issues"]}
    assert issues["order:timestamp"] == 2 and issues["frame_index"] == 1
    assert issues["jump:action"] == 3 and issues["nonfinite:observation.state"] == 4
    assert issues["shape:observation.state"] == 5
    assert issues["offset:state_timestamp:action_timestamp_ns"] == 0
    json.dumps(report, allow_nan=False)


def test_video_pts_gap_and_missing_shard(root):
    video(root / f"videos/{SIDE}/chunk-000/file-000.mp4", [0, 1, 3, 4, 5, 6, 7, 8, 9, 10, 11], black=4)
    report = scan(Source(root), 0, Settings(image_stride=1))
    issues = {i["kind"]: i for i in report["issues"]}
    assert issues[f"offset:{CAM} PTS:{SIDE} PTS"]["frame"] == 2
    assert issues["frame_count"]["camera"] == SIDE
    assert issues["frame_count"]["frame"] == 2
    assert issues["black"]["frame"] == 4
    (root / "data/chunk-000/file-000.parquet").write_bytes(b"broken")
    src = Source(root)
    src.check_index()
    assert src.global_issues and all(src.issues.values())
    assert scan(src, 0, Settings())["issues"][0]["kind"] == "unreadable"


def test_physical_order_detects_interleaved_episodes(root):
    path = root / "data/chunk-000/file-000.parquet"
    data = pd.read_parquet(path).sort_values(["frame_index", "episode_index"])
    data.to_parquet(path, index=False)
    src = Source(root)
    src.check_index()
    for ep in (0, 1):
        assert any("交错" in issue for issue in src.issues[ep])
        assert any("全局 index" in issue for issue in src.issues[ep])


def test_physical_order_across_shards(root):
    path = root / "data/chunk-000/file-000.parquet"
    second = path.with_name("file-001.parquet")
    data = pd.read_parquet(path)
    data.iloc[:6].to_parquet(path, index=False)
    data.iloc[6:].to_parquet(second, index=False)
    meta = root / "meta/episodes.jsonl"
    rows = [json.loads(line) for line in meta.read_text().splitlines()]
    rows[1]["data/file_index"] = 1
    meta.write_text("\n".join(map(json.dumps, rows)))
    src = Source(root)
    src.check_index()
    assert not src.global_issues and not any(src.issues.values())
    data.iloc[6:].assign(index=range(6)).to_parquet(second, index=False)
    src = Source(root)
    src.check_index()
    assert not src.issues[0]
    assert any("全局 index" in issue for issue in src.issues[1])


def test_misordered_tasks_and_invalid_stats(root):
    pd.DataFrame({"task_index": [1, 0]}, index=pd.Index(["place", "pick"], name="task")).to_parquet(
        root / "meta/tasks.parquet"
    )
    path = root / "meta/stats.json"
    stats = json.loads(path.read_text())
    stats["action"]["mean"] = [1]
    del stats["observation.state"]["std"]
    path.write_text(json.dumps(stats))
    src = Source(root)
    assert any("任务索引" in issue for issue in src.global_issues)
    for key in ("action", "observation.state"):
        assert any(key in issue and "维度" in issue for issue in src.global_issues)


def test_review_key_rejects_aliases(root):
    assert local_root(REPO) == root
    for alias in (f"{REPO}/", f" {REPO}", f"{REPO} "):
        with pytest.raises(ValueError):
            local_root(alias)


def test_stationary_tail_does_not_flag_all_motion(root):
    from leforge.dataset_quality.checks import Report

    report = Report(Settings())
    frames = pd.DataFrame({"action": [[x] for x in [0, 1, 2, 3, 4, 104] + [104] * 15]})
    report.motion(frames, "action", {"shape": [1]}, None, 10)
    assert [(i["frame"], i["count"]) for i in report.result()["issues"]] == [(5, 1), (5, 1)]


@pytest.fixture
def api():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from leforge.dataset_quality.api import router

    app = FastAPI()
    app.include_router(router)
    with TestClient(app, base_url="http://testserver/dataset-quality/") as client:
        yield client


def test_scan_review_history_and_stale_writes(root, api):
    overview = api.get("", params={"repo_id": REPO}).json()
    assert not overview["issues"]
    key = {"repo_id": REPO, "revision": overview["revision"]}
    assert api.post("scan", json={**key, "episode": 0}).status_code == 200
    draft = {**key, "generation": 0}
    mark = {"start": 0, "stop": 4, "status": "keep", "note": "manual"}
    assert (
        api.post("review", json={**draft, "episodes": {0: mark, 1: {**mark, "stop": 7}}}).status_code == 400
    )
    assert api.post("review", json={**draft, "episodes": {0: mark}}).json()["generation"] == 1
    assert api.post("review", json={**draft, "episodes": {0: mark}}).status_code == 409
    draft["generation"] = 1
    version = api.post("versions", json={**draft, "name": "first"}).json()[0]
    assert version["episodes"] == 1 and version["frames"] == 4
    api.post("review", json={**draft, "episodes": {0: {**mark, "status": "exclude"}}}).raise_for_status()
    response = api.post("restore", json={**draft, "generation": 2, "version": version["id"]}).json()
    assert response["generation"] == 3 and response["marks"] == {"0": mark}
    assert (
        api.get("", params={"repo_id": REPO}).json()["episodes"][0]["report"]["cameras"][CAM]["decoded"] == 6
    )
    (root / "meta/stats.json").write_text("{}")
    assert api.post("scan", json={**key, "episode": 0}).status_code == 409
    changed = api.get("", params={"repo_id": REPO}).json()
    assert changed["episodes"][0]["report"] is None and changed["episodes"][0]["mark"] is None
    assert not changed["versions"][0]["compatible"]


def test_bad_paths_and_parameters(root, api):
    for repo in ("../user/demo", str(root), "user/../demo"):
        assert api.get("", params={"repo_id": repo}).status_code in (400, 404)
    key = {"repo_id": REPO, "revision": Source(root).revision}
    assert api.post("scan", json={**key, "episode": 3}).status_code == 404
    assert api.post("scan", json={**key, "episode": 1, "settings": {"image_stride": 0}}).status_code == 422
    assert api.post("versions", json={**key, "generation": 0, "name": "empty"}).status_code == 400


def test_build_from_version_not_draft(root, api, tmp_lerobot_home):
    before = Source(root).revision
    req = {"repo_id": REPO, "revision": before}
    keep = {"status": "keep", "start": 1, "stop": 5}
    api.post("review", json={**req, "generation": 0, "episodes": {0: keep}}).raise_for_status()
    version = api.post("versions", json={**req, "generation": 1, "name": "cut"}).json()[0]
    api.post(
        "review", json={**req, "generation": 1, "episodes": {0: {**keep, "status": "exclude"}}}
    ).raise_for_status()
    build = {**req, "version": version["id"], "target": "local/new"}
    assert api.post("build", json={**build, "version": 999}).status_code == 404
    assert api.post("build", json={**build, "target": REPO}).status_code == 409
    assert api.post("build", json=build).json() == {"repo_id": "local/new", "frames": 4, "episodes": 1}
    assert api.post("build", json=build).status_code == 409
    assert Source(root).revision == before
    assert not Source(tmp_lerobot_home / "local/new").rows[0]["success"]


def test_viewer_treats_bad_measurements_as_gaps(root):
    from leforge.datasets import dataset_episode_series

    file = root / "data/chunk-000/file-000.parquet"
    table = pd.read_parquet(file)
    table.at[1, "action"] = [float("inf"), 2.0]
    table.at[1, "observation.state"] = [float("nan"), 1.0]
    table.to_parquet(file)
    result = dataset_episode_series(REPO, 0)
    assert result["action"][1] == [None, 2.0]
    assert result["state"][1] == [None, 1.0]
    assert result["state_names"] == ["j0", "j1"]
    json.dumps(result, allow_nan=False)


def test_frame_preview_checks_shared_video_and_embedded_images(root, api):
    from leforge.dataset_io.common import decode_encoded_image, encode_jpeg

    params = {
        "repo_id": REPO,
        "episode": 1,
        "camera": CAM,
        "frame": 0,
        "source_revision": Source(root).revision,
    }
    result = api.get("frame", params=params)
    assert result.headers["content-type"] == "image/jpeg"
    assert decode_encoded_image(result.content).mean() < 8
    assert api.get("frame", params={**params, "frame": 6}).status_code == 404
    assert api.get("frame", params={**params, "camera": "other"}).status_code == 404
    assert decode_encoded_image(api.get("frame", params={**params, "frame": 1}).content).mean() > 100

    info_path = root / "meta/info.json"
    info = json.loads(info_path.read_text())
    info["features"][CAM]["dtype"] = "image"
    info_path.write_text(json.dumps(info))
    path = root / "data/chunk-000/file-000.parquet"
    data = pd.read_parquet(path)
    data[CAM] = [{"bytes": encode_jpeg(np.full((32, 32, 3), i * 10, dtype=np.uint8))} for i in range(12)]
    data.to_parquet(path)
    assert api.get("frame", params=params).status_code == 409
    params["source_revision"] = Source(root).revision
    assert decode_encoded_image(api.get("frame", params=params).content).mean() == 60
    assert scan(Source(root), 1, Settings())["cameras"][CAM]["decoded"] == 6


def test_chart_preserves_finding_and_neighbors_in_row_order(root):
    from leforge.datasets import dataset_episode_series

    path = root / "data/chunk-000/file-000.parquet"
    data = pd.read_parquet(path)
    data.loc[3, "frame_index"] = 0
    data.to_parquet(path)
    result = dataset_episode_series(REPO, 0, max_points=2, focus_frame=3)
    assert result["frames"] == [0, 2, 3, 4, 5]
    assert [a[0] for a in result["action"]] == result["frames"]


def test_review_rolls_back_on_source_change(root, api, monkeypatch):
    from leforge.dataset_quality import api as quality

    revision = Source(root).revision
    monkeypatch.setattr(quality, "revision", lambda _: "changed")
    mark = {"status": "keep", "start": 0, "stop": 2}
    assert (
        api.post(
            "review", json={"repo_id": REPO, "revision": revision, "generation": 0, "episodes": {0: mark}}
        ).status_code
        == 409
    )
    assert api.get("", params={"repo_id": REPO}).json()["generation"] == 0
