from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.jobs import Job, JobStatus
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.models import SessionLocal, WebhookDelivery

JOB_NAME = "triage_job"
_pool: ArqRedis | None = None


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(get_settings().redis_url)


async def get_pool() -> ArqRedis:
    global _pool
    if _pool is None:
        _pool = await create_pool(redis_settings())
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        closer = getattr(_pool, "aclose", None) or _pool.close
        await closer()
        _pool = None


def backoff_seconds(attempt: int) -> int:
    return min(5 * 2 ** (attempt - 1), 120)


async def first_delivery(delivery_id: str) -> bool:
    pool = await get_pool()
    key = f"delivery:{delivery_id}"
    if not await pool.set(key, 1, nx=True, ex=86400):
        return False
    try:
        async with SessionLocal() as session:
            stmt = insert(WebhookDelivery).values(delivery_id=delivery_id).on_conflict_do_nothing()
            result = await session.execute(stmt)
            await session.commit()
    except Exception:
        await pool.delete(key)  
        raise
    return result.rowcount == 1


async def enqueue_triage(
    repo: str, number: int, post: bool = False, delivery_id: str | None = None
) -> str | None:
    if delivery_id and not await first_delivery(delivery_id):
        return None
    job = await (await get_pool()).enqueue_job(JOB_NAME, repo, number, post)
    return job.job_id if job else None


async def job_status(job_id: str) -> dict:
    job = Job(job_id, await get_pool())
    status = await job.status()
    if status == JobStatus.complete:
        info = await job.result_info()
        return {"status": "done", "result": info.result if info else None}
    return {"status": status.value}