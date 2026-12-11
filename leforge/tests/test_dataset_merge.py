"""Merge job slot: claiming must happen before the slow prep work.

`handle_merge` strips optional columns (shelling out, minutes on big datasets)
and only then spawns the merge subprocess. The old code checked `running`
before that work but set it afterwards, so two clicks could both pass the check
and merge into the same target.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest


def _make_dataset(root: Path, repo: str) -> None:
    meta = root / repo / "meta"
    meta.mkdir(parents=True)
    features = {
        "action": {"dtype": "float32"},
        "observation.state": {"dtype": "float32"},
        # Present on both sources, so merge wants to strip it first.
        "intervention": {"dtype": "bool"},
    }
    (meta / "info.json").write_text(
        json.dumps(
            {
                "features": features,
                "fps": 30,
                "robot_type": "so101_follower",
                "total_episodes": 1,
                "total_frames": 10,
            }
        )
    )


@pytest.fixture
def merge_mod(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from leforge import dataset_merge as m

    monkeypatch.setattr(m, "_cache_root", lambda: tmp_path)
    monkeypatch.setattr(m, "_normalize", lambda *args, **kwargs: None)
    # merge logs live under Path.home(); keep them inside the test dir.
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    with m._merge_lock:
        m._merge_state.clear()
        m._merge_state["running"] = False
    yield m, tmp_path
    with m._merge_lock:
        m._merge_state.clear()
        m._merge_state["running"] = False


def test_merge_slot_is_released_when_spawn_fails(merge_mod, monkeypatch) -> None:
    m, root = merge_mod
    _make_dataset(root, "a")
    _make_dataset(root, "b")
    monkeypatch.setattr(m, "_run_blocking", lambda cmd, timeout=900: (0, ""))

    class Boom:
        def __init__(self, *args, **kwargs):
            raise OSError("no python inside")

    monkeypatch.setattr(m.subprocess, "Popen", Boom)
    request = m.MergeRequest(sources=["a", "b"], target_repo_id="user/c")

    first = m.handle_merge(request)
    assert first["success"] is False
    assert first["status_code"] == 500
    assert m.handle_merge_status()["running"] is False

    # The slot must be free again: a retry fails on its own merits, not with 409.
    second = m.handle_merge(request)
    assert second["success"] is False
    assert second["status_code"] == 500


def test_second_merge_is_rejected_while_prep_is_running(merge_mod, monkeypatch) -> None:
    m, root = merge_mod
    _make_dataset(root, "a")
    _make_dataset(root, "b")

    entered = threading.Event()
    release = threading.Event()

    def slow_strip(cmd, timeout=900):
        entered.set()
        release.wait(10)
        return 0, ""

    monkeypatch.setattr(m, "_run_blocking", slow_strip)

    class FakeProc:
        pid = 4242

        def wait(self):
            release.wait(10)
            return 0

    monkeypatch.setattr(m.subprocess, "Popen", lambda *a, **k: FakeProc())

    request = m.MergeRequest(sources=["a", "b"], target_repo_id="user/c")
    result: dict = {}
    worker = threading.Thread(target=lambda: result.update(m.handle_merge(request)))
    worker.start()
    try:
        assert entered.wait(10), "the first merge never reached the prep stage"
        blocked = m.handle_merge(request)
        assert blocked["success"] is False
        assert blocked["status_code"] == 409
    finally:
        release.set()
        worker.join(timeout=10)

    assert not worker.is_alive()
    assert result.get("success") is True
