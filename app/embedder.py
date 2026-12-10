import asyncio
import time
from functools import lru_cache

from google import genai
from google.genai import errors, types
from sqlalchemy import func, select, update

from app.config import get_settings
from app.models import Issue, SessionLocal, engine

MAX_CHARS = 2000           
BATCH_SIZE = 20          
MAX_TRIES = 5
TOKENS_PER_MINUTE = 25_000  


@lru_cache
def _client() -> genai.Client:
    return genai.Client(api_key=get_settings().gemini_api_key)


def build_text(title: str, body: str | None) -> str:
    return f"{title}\n\n{body or ''}".strip()[:MAX_CHARS]


async def embed_texts(texts: list[str]) -> list[list[float]]:
    s = get_settings()
    config = types.EmbedContentConfig(
        task_type="SEMANTIC_SIMILARITY", output_dimensionality=s.embedding_dim
    )
    for attempt in range(MAX_TRIES):
        try:
            resp = await asyncio.wait_for(
                _client().aio.models.embed_content(
                    model=s.gemini_embed_model, contents=texts, config=config
                ),
                timeout=60,
            )
            vectors = [e.values for e in resp.embeddings]
            if len(vectors) != len(texts):
                raise ValueError(f"Asked for {len(texts)} embeddings, got {len(vectors)}")
            return vectors
        except (asyncio.TimeoutError, errors.APIError) as exc:
            if "PerDay" in str(exc):
                raise SystemExit("Gemini daily embedding limit reached. Progress is saved, run again later.")
            retryable = isinstance(exc, asyncio.TimeoutError) or exc.code in (429, 500, 503)
            if not retryable or attempt == MAX_TRIES - 1:
                raise
            wait = 5 * 2**attempt
            print(f"  Gemini busy ({type(exc).__name__}), waiting {wait}s")
            await asyncio.sleep(wait)


def _fmt(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}m {secs:02d}s"


async def _pause(seconds: float) -> None:
    for remaining in range(int(seconds), 0, -1):
        print(f"  next batch in {remaining}s   ", end="\r", flush=True)
        await asyncio.sleep(1)
    print(" " * 30, end="\r")


async def embed_pending(repo: str | None = None) -> int:
    async with SessionLocal() as session:
        total, already = (await session.execute(select(func.count(), func.count(Issue.embedding)))).one()
    print(f"Total issues: {total} | already embedded: {already} | to do now: {total - already}")
    start, done, batches = time.monotonic(), 0, 0
    while True:
        async with SessionLocal() as session:  # closed before the slow Gemini call
            query = select(Issue.id, Issue.title, Issue.body).where(Issue.embedding.is_(None))
            if repo:
                query = query.where(Issue.repo == repo)
            rows = (await session.execute(query.order_by(Issue.id).limit(BATCH_SIZE))).all()
        if not rows:
            print(f"Done: {done} issues embedded this run in {_fmt(time.monotonic() - start)} ({batches} batches)")
            return done
        texts = [build_text(r.title, r.body) for r in rows]
        began = time.monotonic()
        vectors = await embed_texts(texts)
        gemini_secs = time.monotonic() - began
        async with SessionLocal() as session:
            for row, vector in zip(rows, vectors):
                await session.execute(update(Issue).where(Issue.id == row.id).values(embedding=vector))
            await session.commit()
        done += len(rows)
        batches += 1
        pause = max(1.0, sum(len(t) for t in texts) / 3 / TOKENS_PER_MINUTE * 60)
        overall = already + done
        print(
            f"batch {batches:>3} | {overall:>5} / {total} | {100 * overall / total:>3.0f}% "
            f"| gemini {gemini_secs:.1f}s | pause {pause:.0f}s "
            f"| elapsed {_fmt(time.monotonic() - start)}"
        )
        await _pause(pause)


async def main() -> None:
    await embed_pending()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())