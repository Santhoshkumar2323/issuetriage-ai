import argparse
import asyncio
import random
import statistics

from sqlalchemy import select

from app.config import REPOS, get_settings
from app.duplicate_search import search
from app.models import Issue, SessionLocal, engine

THRESHOLDS = (0.80, 0.84, 0.86, 0.88, 0.90, 0.92, 0.94)
TOP_K = 5
NEGATIVES = 300


def top(hits):
    return hits[0] if hits else (None, -1.0)


async def top_hits(repo, row, canon):
    vector = [float(x) for x in row.embedding]
    async with SessionLocal() as session:
        hits = await search(session, repo, vector, TOP_K, row.number, row.github_created_at)
    return [(canon[number], score) for number, _title, score in hits]


async def evaluate(repo):
    async with SessionLocal() as session:
        query = select(Issue).where(Issue.repo == repo).order_by(Issue.number)
        rows = (await session.execute(query)).scalars().all()
    ready = [r for r in rows if r.embedding is not None]
    if len(ready) < len(rows):
        print(f"WARNING {repo}: only {len(ready)} of {len(rows)} issues are embedded, run python -m app.embedder first")
    canon = {r.number: (r.duplicate_of if r.is_duplicate and r.duplicate_of else r.number) for r in rows}
    created = {r.number: r.github_created_at for r in ready}
    positives = [
        r for r in ready
        if r.is_duplicate and r.duplicate_of in created and created[r.duplicate_of] < r.github_created_at
    ]
    originals = {r.duplicate_of for r in rows if r.duplicate_of}
    ordinary = [r for r in ready if not r.is_duplicate and r.number not in originals]
    negatives = random.Random(7).sample(ordinary, min(NEGATIVES, len(ordinary)))
    pos = [(r.duplicate_of, await top_hits(repo, r, canon)) for r in positives]
    neg = [await top_hits(repo, r, canon) for r in negatives]
    return pos, neg


def report(name, pos, neg):
    total = len(pos)
    print(f"\n{name}: {total} duplicates with a known original, {len(neg)} ordinary issues")
    for k in (1, 3, 5):
        found = sum(1 for truth, hits in pos if truth in [c for c, _ in hits[:k]])
        print(f"  original found in top {k}: {found}/{total} = {found / total:.0%}")
    dup_scores = [top(hits)[1] for _, hits in pos]
    ordinary_scores = [top(hits)[1] for hits in neg]
    print(f"  median best similarity: duplicates {statistics.median(dup_scores):.3f}, ordinary issues {statistics.median(ordinary_scores):.3f}")
    print("  threshold | recall | precision | false alarms on ordinary issues")
    best = (-1.0, 0.0)
    for t in THRESHOLDS:
        tp = sum(1 for truth, hits in pos if top(hits)[1] >= t and top(hits)[0] == truth)
        wrong = sum(1 for truth, hits in pos if top(hits)[1] >= t and top(hits)[0] != truth)
        alarms = sum(1 for hits in neg if top(hits)[1] >= t)
        recall = tp / total
        flagged = tp + wrong + alarms
        precision = tp / flagged if flagged else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        print(f"     {t:.2f}   | {recall:5.0%}  | {precision:6.0%}   | {alarms}/{len(neg)} = {alarms / len(neg):.0%}")
        best = max(best, (f1, t))
    print(f"  best balance of recall and precision at threshold {best[1]:.2f}")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo")
    args = parser.parse_args()
    for cfg in REPOS:
        if args.repo and cfg.name != args.repo:
            continue
        pos, neg = await evaluate(cfg.name)
        if pos and neg:
            report(cfg.name, pos, neg)
        else:
            print(f"{cfg.name}: not enough embedded issues to evaluate")
    print(f"\nthreshold currently in settings: {get_settings().similarity_threshold}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())