import asyncio
import os

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Issue, SessionLocal, engine

COLUMNS = (
    "repo", "number", "title", "body", "state", "labels", "is_duplicate",
    "duplicate_of", "github_created_at", "embedding", "fetched_at",
)
BATCH = 100


def as_dict(row):
    data = {name: getattr(row, name) for name in COLUMNS}
    if data["embedding"] is not None:
        data["embedding"] = [float(x) for x in data["embedding"]]
    return data


async def main():
    target = create_async_engine(os.environ["NEON_DATABASE_URL"], pool_pre_ping=True)
    neon = async_sessionmaker(target, expire_on_commit=False)
    async with neon() as session:
        existing = await session.scalar(select(func.count()).select_from(Issue))
    if existing:
        raise SystemExit(f"Neon already holds {existing} issues, nothing copied")
    async with SessionLocal() as session:
        rows = (await session.execute(select(Issue).order_by(Issue.id))).scalars().all()
    data = [as_dict(row) for row in rows]
    async with neon() as session:
        for start in range(0, len(data), BATCH):
            await session.execute(insert(Issue), data[start : start + BATCH])
            await session.commit()
            print(f"copied {min(start + BATCH, len(data))} / {len(data)}")
        query = select(Issue.repo, func.count(), func.count(Issue.embedding)).group_by(Issue.repo)
        for repo, total, embedded in (await session.execute(query)).all():
            print(f"{repo}: {total} issues, {embedded} embedded")
    await target.dispose()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())