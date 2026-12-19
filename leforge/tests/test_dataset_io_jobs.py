"""Concurrency tests for the dataset import/export job slot.

The import and export workers share one global progress record, so starting a
second job while one runs has to be rejected atomically; otherwise two clicks
land in the same critical window and both workers write the same target dir.
"""

from __future__ import annotations

import threading

import pytest


@pytest.fixture
def io_jobs():
    from leforge.dataset_io import jobs

    jobs._fail("test-reset")
    yield jobs
    jobs._fail("test-cleanup")


def test_claim_rejects_second_caller_without_clobbering_state(io_jobs) -> None:
    io_jobs._claim("import", "检查源数据…")
    assert io_jobs.get_io_progress()["active"] is True
    assert io_jobs.get_io_progress()["kind"] == "import"

    with pytest.raises(RuntimeError, match="正在进行"):
        io_jobs._claim("export", "读取数据集…")

    # The rejected claim must leave the running job's record untouched.
    progress = io_jobs.get_io_progress()
    assert progress["active"] is True
    assert progress["kind"] == "import"
    assert progress["phase"] == "检查源数据…"


def test_slot_is_reusable_after_the_job_finishes(io_jobs) -> None:
    io_jobs._claim("import", "检查源数据…")
    io_jobs._fail("boom")

    io_jobs._claim("export", "读取数据集…")
    progress = io_jobs.get_io_progress()
    assert progress["active"] is True
    assert progress["kind"] == "export"
    assert progress["error"] is None


def test_only_one_of_concurrent_claims_wins(io_jobs) -> None:
    """Eight threads released at once must produce exactly one winner."""
    workers = 8
    barrier = threading.Barrier(workers)
    wins: list[str] = []
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        barrier.wait()
        try:
            io_jobs._claim("import", f"worker-{index}")
            wins.append(f"worker-{index}")
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert wins, "no worker claimed the slot"
    assert len(wins) == 1
    assert len(errors) == workers - 1
    assert all(isinstance(exc, RuntimeError) for exc in errors)


def test_bad_import_request_does_not_leave_the_slot_claimed(io_jobs) -> None:
    with pytest.raises(ValueError):
        io_jobs.start_import(
            io_jobs.ImportRequest(
                preset="not_a_format",
                source_path=".",
                target_repo_id="user/dataset",
            )
        )

    assert io_jobs.get_io_progress()["active"] is False

    # And the slot is still usable afterwards.
    io_jobs._claim("export", "读取数据集…")
    assert io_jobs.get_io_progress()["active"] is True
