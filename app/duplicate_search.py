from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.embedder import build_text, embed_texts
from app.models import Issue
from app.schemas import DuplicateMatch
from app.verifier import verify

TOP_K = 3


async def search(
    session: AsyncSession, repo: str, vector: list[float], k: int = 1,
    exclude: int | None = None, before: datetime | None = None,
) -> list[tuple[int, str, float]]:
    distance = Issue.embedding.cosine_distance(vector).label("distance")
    query = select(Issue.number, Issue.title, distance).where(
        Issue.repo == repo, Issue.embedding.is_not(None)
    )
    if exclude is not None:
        query = query.where(Issue.number != exclude)
    if before is not None:
        query = query.where(Issue.github_created_at < before)
    rows = (await session.execute(query.order_by(distance).limit(k))).all()
    return [(r.number, r.title, 1 - float(r.distance)) for r in rows]


async def canonical(session: AsyncSession, repo: str, number: int) -> int:
    original = await session.scalar(
        select(Issue.duplicate_of).where(
            Issue.repo == repo, Issue.number == number, Issue.is_duplicate.is_(True)
        )
    )
    return original or number


async def candidate_texts(session: AsyncSession, repo: str, numbers: list[int]) -> list[dict]:
    query = select(Issue.number, Issue.title, Issue.body).where(
        Issue.repo == repo, Issue.number.in_(numbers)
    )
    found = {r.number: {"number": r.number, "title": r.title, "body": r.body}
             for r in (await session.execute(query)).all()}
    return [found[n] for n in numbers if n in found]


async def by_threshold(session, repo, hits, threshold) -> DuplicateMatch:
    number, _title, score = hits[0]
    if score < threshold:
        reason = f"Closest was #{number} at {score:.2f}, below the {threshold:.2f} threshold"
        return DuplicateMatch(checked=True, score=round(score, 4), reason=reason)
    original = await canonical(session, repo, number)
    note = f"Closest match #{number} is itself a duplicate of #{original}" if original != number else None
    return DuplicateMatch(
        checked=True, is_duplicate=True, of_issue=original, score=round(score, 4), reason=note
    )


async def by_verifier(session, repo, title, body, hits) -> DuplicateMatch:
    settings = get_settings()
    best: dict[int, float] = {}
    for number, _title, score in hits:
        if score >= settings.candidate_threshold:
            best.setdefault(await canonical(session, repo, number), score)
    top_score = round(hits[0][2], 4)
    if not best:
        return DuplicateMatch(checked=True, score=top_score, reason="No stored issue is similar enough to check")
    texts = await candidate_texts(session, repo, list(best))
    await session.commit()
    verdict = await verify(repo, title, body, texts)
    if verdict.duplicate_of is None or verdict.confidence < settings.verify_min_confidence:
        if verdict.duplicate_of is None:
            said = f"found no match (confidence {verdict.confidence:.2f})"
        else:
            said = (
                f"suggested #{verdict.duplicate_of} but confidence {verdict.confidence:.2f} "
                f"is below {settings.verify_min_confidence:.2f}"
            )
        reason = f"Checked {len(texts)} similar issues, the verifier ({verdict.provider}) {said}"
        return DuplicateMatch(checked=True, score=top_score, reason=reason)
    return DuplicateMatch(
        checked=True, is_duplicate=True, of_issue=verdict.duplicate_of,
        score=round(best[verdict.duplicate_of], 4),
        reason=f"Confirmed by {verdict.provider} (confidence {verdict.confidence:.2f})",
    )


async def find_duplicate(
    session: AsyncSession, repo: str, title: str, body: str | None,
    exclude: int | None = None, before: datetime | None = None,
) -> DuplicateMatch:
    stored = await session.scalar(
        select(func.count()).select_from(Issue).where(
            Issue.repo == repo, Issue.embedding.is_not(None)
        )
    )
    await session.commit()
    if not stored:
        return DuplicateMatch(checked=False, reason=f"No stored history for {repo}")
    vector = (await embed_texts([build_text(title, body)]))[0]
    settings = get_settings()
    hits = await search(session, repo, vector, TOP_K if settings.verify_enabled else 1, exclude, before)
    if not hits:
        return DuplicateMatch(checked=True, reason="No stored issue to compare with")
    if settings.verify_enabled:
        return await by_verifier(session, repo, title, body, hits)
    return await by_threshold(session, repo, hits, settings.similarity_threshold)