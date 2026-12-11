"""Tests for the Hub model push request defaults and propagation."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def fake_hf_api(monkeypatch: pytest.MonkeyPatch) -> list:
    """Capture create_repo calls without touching the network."""
    from leforge import model_push

    calls: list = []

    class FakeApi:
        def __init__(self, token=None):
            self.token = token

        def create_repo(self, **kwargs):
            calls.append(kwargs)

        def upload_folder(self, **kwargs):
            pass

    monkeypatch.setitem(__import__("sys").modules, "huggingface_hub", __import__("types").SimpleNamespace(HfApi=FakeApi))
    monkeypatch.setattr(model_push, "_persist", lambda: None)
    return calls


def test_push_model_request_defaults_to_private() -> None:
    from leforge.model_push import PushModelRequest

    assert PushModelRequest(job_id="j1").private is True


def test_run_passes_private_to_create_repo(fake_hf_api: list, tmp_path: Path) -> None:
    from leforge.model_push import _run

    _run("j1", tmp_path, "user/model", token="tok", private=True)
    assert fake_hf_api[-1]["private"] is True

    _run("j2", tmp_path, "user/model", token="tok", private=False)
    assert fake_hf_api[-1]["private"] is False
