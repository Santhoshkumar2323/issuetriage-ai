import argparse
import asyncio
import json
import random
import time
from dataclasses import asdict
from pathlib import Path

from sqlalchemy import select

from app.config import REPOS, get_settings
from app.duplicate_search import candidate_texts, search
from app.models import Issue, SessionLocal, engine
from app.verifier import Verdict, verify
from scripts.budget import Budget
from scripts.verify_report import report

TOP_K = 3
CACHE = Path(__file__).with_name("verify_cache.json")


def pack(result):
    return {**result, "verdict": result["verdict"] and asdict(result["verdict"])}


def unpack(data):
    return {**data, "verdict": data["verdict"] and Verdict(**data["verdict"])}


async def judge(repo, row, canon, budget):
    vector = [float(x) for x in row.embedding]
    async with SessionLocal() as session:
        hits = await search(session, repo, vector, TOP_K, row.number, row.github_created_at)
        best = {}
        for number, _title, score in hits:
            if score >= get_settings().candidate_threshold:
                best.setdefault(canon[number], score)
        texts = await candidate_texts(session, repo, list(best))
    result = {
        "number": row.number,
        "top": (canon[hits[0][0]], hits[0][2]) if hits else (None, -1.0),
        "candidates": list(best), "verdict": None, "failed": False, "seconds": 0.0,
    }
    if not texts:
        return result
    await budget.wait()
    started = time.monotonic()
    try:
        result["verdict"] = await verify(repo, row.title, row.body, texts)
        budget.record(result["verdict"].input_tokens + result["verdict"].output_tokens)
    except Exception:
        result["failed"] = True
        budget.record(budget.estimate)
    result["seconds"] = time.monotonic() - started
    return result


async def run(name, label, group, canon, budget, cache):
    out = []
    for i, row in enumerate(group, 1):
        key = f"{name}#{row.number}"
        if key in cache:
            result = unpack(cache[key])
        elif budget.exhausted():
            print(f"\n  stopped: token budget of {budget.max_tokens} reached")
            break
        else:
            result = await judge(name, row, canon, budget)
            if not result["failed"]:
                cache[key] = pack(result)
                CACHE.write_text(json.dumps(cache))
        out.append((row.duplicate_of, result))
        print(f"\r  {name} {label}: {i}/{len(group)}  tokens used {budget.used}", end="", flush=True)
    print()
    return out


async def evaluate(cfg, limit, budget, cache):
    async with SessionLocal() as session:
        query = select(Issue).where(Issue.repo == cfg.name).order_by(Issue.number)
        rows = (await session.execute(query)).scalars().all()
    ready = [r for r in rows if r.embedding is not None]
    canon = {r.number: (r.duplicate_of if r.is_duplicate and r.duplicate_of else r.number) for r in rows}
    created = {r.number: r.github_created_at for r in ready}
    originals = {r.duplicate_of for r in rows if r.duplicate_of}
    positives = [
        r for r in ready
        if r.is_duplicate and created.get(r.duplicate_of, r.github_created_at) < r.github_created_at
    ]
    ordinary = [r for r in ready if not r.is_duplicate and r.number not in originals]
    pick = random.Random(11)
    positives = pick.sample(positives, min(limit, len(positives)))
    ordinary = pick.sample(ordinary, min(limit, len(ordinary)))
    pos = await run(cfg.name, "duplicates", positives, canon, budget, cache)
    neg = [result for _, result in await run(cfg.name, "ordinary", ordinary, canon, budget, cache)]
    return pos, neg, len(pos) == len(positives) and len(neg) == len(ordinary)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--max-tokens", type=int, default=150000)
    args = parser.parse_args()
    budget = Budget(args.max_tokens)
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    for cfg in [c for c in REPOS if not args.repo or c.name == args.repo]:
        pos, neg, complete = await evaluate(cfg, args.limit, budget, cache)
        if complete:
            report(cfg.name, pos, neg)
        else:
            print(f"{cfg.name}: not finished. Run the same command again later, finished issues are saved.")
    print(f"tokens used this run: {budget.used} in {budget.calls} calls (Groq free limit: 200,000 per day, 8,000 per minute)")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())