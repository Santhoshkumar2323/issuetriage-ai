from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text

from app.jobs import close_pool, enqueue_triage, get_pool, job_status
from app.models import FailedJob, SessionLocal, TriageLog, engine
from app.schemas import TriageUrlRequest
from app.security import limit_by_ip
from app.webhook import router as webhook_router

DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
STATE_NAMES = {
    "queued": "queued", "deferred": "queued", "in_progress": "running", "not_found": "expired",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await close_pool()
    await engine.dispose()


app = FastAPI(title="IssueTriage AI", lifespan=lifespan)
app.include_router(webhook_router)
if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/", include_in_schema=False)
async def home():
    index = DIST / "index.html"
    if not index.is_file():
        raise HTTPException(503, "The frontend is not built yet. Run npm run build in the frontend folder.")
    return FileResponse(index)


@app.post("/triage-url", status_code=202, dependencies=[Depends(limit_by_ip)])
async def triage_url(request: TriageUrlRequest):
    repo, number = request.parse()
    job_id = await enqueue_triage(repo, number, post=False)
    if job_id is None:
        raise HTTPException(503, "Could not queue the job, please try again")
    return {"job_id": job_id, "repo": repo, "issue_number": number}


@app.get("/triage-url/{job_id}")
async def triage_result(job_id: str):
    info = await job_status(job_id)
    if info["status"] != "done":
        return {"status": STATE_NAMES.get(info["status"], info["status"])}
    result = info["result"] or {}
    if "error" in result:
        return {"status": "error", "http_status": result.get("status"), "message": result["error"]}
    return {"status": "done", "result": result}


@app.get("/health")
async def health():
    checks = {"database": False, "redis": False}
    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = True
    except Exception:
        pass
    try:
        checks["redis"] = bool(await (await get_pool()).ping())
    except Exception:
        pass
    ok = all(checks.values())
    body = {"status": "ok" if ok else "degraded", **checks}
    return JSONResponse(body, status_code=200 if ok else 503)


@app.get("/stats")
async def stats():
    async with SessionLocal() as session:
        row = (
            await session.execute(
                select(
                    func.count(),
                    func.avg(TriageLog.latency_ms),
                    func.percentile_cont(0.95).within_group(TriageLog.latency_ms),
                    func.sum(TriageLog.input_tokens),
                    func.sum(TriageLog.output_tokens),
                    func.count(TriageLog.duplicate_of),
                )
            )
        ).one()
        by_provider = (
            await session.execute(select(TriageLog.provider, func.count()).group_by(TriageLog.provider))
        ).all()
        failed = await session.scalar(
            select(func.count()).select_from(FailedJob).where(FailedJob.replayed.is_(False))
        )
    total, avg_ms, p95_ms, tokens_in, tokens_out, duplicates = row
    return {
        "issues_triaged": total,
        "avg_latency_ms": round(avg_ms or 0),
        "p95_latency_ms": round(p95_ms or 0),
        "input_tokens": int(tokens_in or 0),
        "output_tokens": int(tokens_out or 0),
        "duplicates_found": duplicates,
        "by_provider": {name: count for name, count in by_provider},
        "failed_jobs_waiting": failed,
    }