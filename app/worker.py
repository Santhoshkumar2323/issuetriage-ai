import asyncio
import time

from arq import Retry

from app.actions import apply
from app.config import get_settings
from app.dlq import record_failure
from app.duplicate_search import find_duplicate
from app.github_client import GitHubClient, GitHubError
from app.jobs import JOB_NAME, backoff_seconds, close_pool
from app.jobs import redis_settings as make_redis_settings
from app.models import SessionLocal, TriageLog, engine
from app.schemas import DuplicateMatch, TriageResponse, TriageResult
from app.triager import triage_issue


async def _duplicate(repo: str, issue: dict) -> DuplicateMatch:
    try:
        async with SessionLocal() as session:
            return await find_duplicate(
                session, repo, issue["title"], issue["body"],
                exclude=issue["number"], before=issue["created_at"],
            )
    except (Exception, SystemExit) as exc:
        print(f"duplicate check failed for {repo}#{issue['number']}: {type(exc).__name__}: {str(exc)[:200]}", flush=True)
        return DuplicateMatch(
            checked=False, reason=f"Duplicate check unavailable ({type(exc).__name__})"
        )


async def _save_log(repo: str, number: int, result: TriageResult, out, ms: int, posted: bool):
    dup = result.duplicate
    async with SessionLocal() as session:
        session.add(
            TriageLog(
                repo=repo, issue_number=number, issue_type=result.type.value,
                priority=result.priority.value, duplicate_of=dup.of_issue,
                duplicate_score=dup.score, confidence=result.confidence,
                provider=out.provider, input_tokens=out.input_tokens,
                output_tokens=out.output_tokens, latency_ms=ms, posted=posted,
                result=result.model_dump(mode="json"),
            )
        )
        await session.commit()


async def process_issue(repo: str, number: int, post: bool) -> dict:
    started = time.monotonic()
    async with GitHubClient() as gh:
        issue = await gh.get_issue(repo, number)
        duplicate, out = await asyncio.gather(
            _duplicate(repo, issue), triage_issue(repo, issue["title"], issue["body"])
        )
        result = TriageResult(**out.triage.model_dump(), duplicate=duplicate)
        plan = await apply(gh, repo, number, result, post)
    ms = int((time.monotonic() - started) * 1000)
    await _save_log(repo, number, result, out, ms, plan["posted"])
    response = TriageResponse(
        repo=repo, issue_number=number, title=issue["title"],
        result=result, provider=out.provider, latency_ms=ms,
    )
    return {**response.model_dump(mode="json"), **plan}


async def triage_job(ctx: dict, repo: str, number: int, post: bool = False) -> dict:
    try:
        return await process_issue(repo, number, post)
    except GitHubError as exc:
        if exc.status in (400, 404):
            return {"error": exc.message, "status": exc.status}
        failure: Exception = exc
    except Exception as exc:
        failure = exc
    attempt = ctx["job_try"]
    print(f"triage_job {repo}#{number} try {attempt} failed: {type(failure).__name__}: {str(failure)[:300]}", flush=True)
    if attempt < get_settings().max_job_tries:
        raise Retry(defer=backoff_seconds(attempt))
    payload = {"repo": repo, "number": number, "post": post}
    await record_failure(JOB_NAME, payload, f"{type(failure).__name__}: {failure}", attempt)
    return {"error": "Triage failed after several tries and was saved for review", "status": 500}


async def on_shutdown(ctx: dict) -> None:
    await close_pool()
    await engine.dispose()


class WorkerSettings:
    functions = [triage_job]
    redis_settings = make_redis_settings()
    max_jobs = get_settings().max_jobs
    max_tries = get_settings().max_job_tries + 1
    job_timeout = 300
    keep_result = 3600
    on_shutdown = on_shutdown