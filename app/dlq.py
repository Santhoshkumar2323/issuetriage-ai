import asyncio
import sys

from sqlalchemy import select, update

from app.jobs import close_pool, enqueue_triage
from app.models import FailedJob, SessionLocal, engine


async def record_failure(job_name: str, payload: dict, error: str, attempts: int) -> int:
    async with SessionLocal() as session:
        row = FailedJob(job_name=job_name, payload=payload, error=error[:2000], attempts=attempts)
        session.add(row)
        await session.commit()
        return row.id


async def list_failed(limit: int = 20, include_replayed: bool = False) -> list[dict]:
    query = select(FailedJob).order_by(FailedJob.id.desc()).limit(limit)
    if not include_replayed:
        query = query.where(FailedJob.replayed.is_(False))
    async with SessionLocal() as session:
        rows = (await session.execute(query)).scalars().all()
    return [
        {
            "id": r.id, "job_name": r.job_name, "payload": r.payload, "error": r.error,
            "attempts": r.attempts, "replayed": r.replayed,
            "failed_at": r.failed_at.isoformat() if r.failed_at else None,
        }
        for r in rows
    ]


async def replay(failed_id: int) -> str | None:
    async with SessionLocal() as session:
        row = await session.get(FailedJob, failed_id)
        if row is None or row.replayed:
            return None
        payload = dict(row.payload)
    job_id = await enqueue_triage(payload["repo"], payload["number"], payload.get("post", False))
    if job_id:
        async with SessionLocal() as session:
            await session.execute(
                update(FailedJob).where(FailedJob.id == failed_id).values(replayed=True)
            )
            await session.commit()
    return job_id


async def _cli() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "replay":
        print("new job id:", await replay(int(sys.argv[2])))
    else:
        for row in await list_failed():
            print(row)
    await close_pool()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_cli())