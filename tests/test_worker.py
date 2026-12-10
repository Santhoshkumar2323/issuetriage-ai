from types import SimpleNamespace

import pytest
from arq import Retry

import app.worker as worker
from app.github_client import GitHubError

PAYLOAD = {"repo": "o/r", "number": 7, "post": False}


@pytest.fixture
def wire(settings, monkeypatch):
    saved, waits = [], []

    async def record_failure(job_name, payload, error, attempts):
        saved.append((job_name, payload, error, attempts))
        return 1

    def make_process(result=None, error=None):
        async def process_issue(repo, number, post):
            if error:
                raise error
            return result

        monkeypatch.setattr(worker, "process_issue", process_issue)

    monkeypatch.setattr(worker, "record_failure", record_failure)
    monkeypatch.setattr(worker, "backoff_seconds", lambda attempt: waits.append(attempt) or 1)
    return SimpleNamespace(saved=saved, waits=waits, process=make_process)


async def test_success_returns_the_result(wire):
    wire.process(result={"ok": True})
    assert await worker.triage_job({"job_try": 1}, "o/r", 7, False) == {"ok": True}
    assert wire.saved == [] and wire.waits == []


@pytest.mark.parametrize("status", [400, 404])
async def test_bad_links_are_answered_at_once_without_retries(wire, status):
    wire.process(error=GitHubError(status, "Not found"))
    result = await worker.triage_job({"job_try": 1}, "o/r", 7, False)
    assert result == {"error": "Not found", "status": status}
    assert wire.saved == [] and wire.waits == []


@pytest.mark.parametrize("error", [RuntimeError("boom"), GitHubError(503, "down")])
async def test_other_failures_are_retried_with_growing_waits(wire, error):
    wire.process(error=error)
    for attempt in (1, 2):
        with pytest.raises(Retry):
            await worker.triage_job({"job_try": attempt}, "o/r", 7, False)
    assert wire.waits == [1, 2] and wire.saved == []


async def test_last_failed_try_goes_to_the_dead_letter_table(wire):
    wire.process(error=RuntimeError("boom"))
    result = await worker.triage_job({"job_try": 3}, "o/r", 7, False)
    assert result["status"] == 500
    assert wire.saved == [("triage_job", PAYLOAD, "RuntimeError: boom", 3)]