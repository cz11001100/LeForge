"""Cloud training needs a Hub copy of the (possibly sim-local) dataset."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

import leforge.record as record


def _make_local_dataset(root: Path, repo_id: str) -> None:
    meta = root / repo_id / "meta"
    meta.mkdir(parents=True)
    (meta / "info.json").write_text("{}")


def test_local_dataset_without_login_is_refused(monkeypatch, tmp_path) -> None:
    _make_local_dataset(tmp_path, "local/sim_demo")
    monkeypatch.setattr(record, "HF_LEROBOT_HOME", tmp_path)
    monkeypatch.setattr("leforge.utils.hf_auth.cached_whoami", lambda: {})

    with pytest.raises(ValueError, match="登录"):
        record.ensure_dataset_on_hub("local/sim_demo")


def test_local_dataset_is_pushed_privately_to_the_user(monkeypatch, tmp_path) -> None:
    _make_local_dataset(tmp_path, "local/sim_demo")
    monkeypatch.setattr(record, "HF_LEROBOT_HOME", tmp_path)
    monkeypatch.setattr("leforge.utils.hf_auth.cached_whoami", lambda: {"name": "alice"})

    class _Api:
        @staticmethod
        def dataset_info(repo_id):
            raise RuntimeError("not uploaded yet")

    monkeypatch.setattr("huggingface_hub.HfApi", _Api)
    calls = []

    def fake_upload(request):
        calls.append(request)
        return {"success": True}

    monkeypatch.setattr(record, "handle_upload_dataset", fake_upload)

    assert record.ensure_dataset_on_hub("local/sim_demo") == "alice/sim_demo"
    assert len(calls) == 1
    assert calls[0].dataset_repo_id == "local/sim_demo"
    assert calls[0].target_repo_id == "alice/sim_demo"
    assert calls[0].private is True


def test_recent_hub_copy_is_reused(monkeypatch, tmp_path) -> None:
    _make_local_dataset(tmp_path, "local/sim_demo")
    time.sleep(0.01)
    monkeypatch.setattr(record, "HF_LEROBOT_HOME", tmp_path)
    monkeypatch.setattr("leforge.utils.hf_auth.cached_whoami", lambda: {"name": "alice"})

    class _HubInfo:
        lastModified = None

    _HubInfo.lastModified = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)

    class _Api:
        @staticmethod
        def dataset_info(repo_id):
            assert repo_id == "alice/sim_demo"
            return _HubInfo()

    monkeypatch.setattr("huggingface_hub.HfApi", _Api)

    def fail_upload(request):
        raise AssertionError("a fresh Hub copy should not be uploaded again")

    monkeypatch.setattr(record, "handle_upload_dataset", fail_upload)
    assert record.ensure_dataset_on_hub("local/sim_demo") == "alice/sim_demo"


def test_foreign_namespace_without_hub_copy_is_refused(monkeypatch, tmp_path) -> None:
    _make_local_dataset(tmp_path, "someone/real_demo")
    monkeypatch.setattr(record, "HF_LEROBOT_HOME", tmp_path)
    monkeypatch.setattr("leforge.utils.hf_auth.cached_whoami", lambda: {"name": "alice"})

    class _Api:
        @staticmethod
        def dataset_info(repo_id):
            raise RuntimeError("missing")

    monkeypatch.setattr("huggingface_hub.HfApi", _Api)
    with pytest.raises(ValueError, match="Upload"):
        record.ensure_dataset_on_hub("someone/real_demo")