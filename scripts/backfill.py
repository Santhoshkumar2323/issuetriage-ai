import argparse
import asyncio
import re

from sqlalchemy.dialects.postgresql import insert

from app.config import get_repo
from app.github_client import GitHubClient, GitHubError
from app.models import Issue, SessionLocal, engine

MAX_BODY = 8000
UPDATE_COLUMNS = (
    "title", "body", "state", "labels", "is_duplicate", "duplicate_of", "github_created_at"
)


def find_original(repo: str, number: int, author: str | None, comments: list[dict]) -> int | None:
    patterns = [
        re.compile(rf"github\.com/{re.escape(repo)}/issues/(\d+)", re.IGNORECASE),
        re.compile(r"(?<![\w/&])#(\d+)\b"),
        re.compile(r"/duplicate\s+#?(\d+)"),
    ]
    found: list[int] = []
    for comment in comments:
        if comment["user"] == author:
            continue  
        for pattern in patterns:
            for match in pattern.finditer(comment["body"]):
                n = int(match.group(1))
                if n != number and n not in found:
                    found.append(n)
    return found[0] if len(found) == 1 else None


async def collect(gh, repo, label, wanted, only_labelled) -> list[dict]:
    out, page = [], 1
    while len(out) < wanted:
        batch = await gh.list_issues(repo, page, label=label if only_labelled else None)
        if not batch:
            break
        if not only_labelled:
            batch = [i for i in batch if label not in i["labels"]]
        out.extend(batch)
        page += 1
    return out[:wanted]


async def resolve(gh, repo, dup, sem) -> None:
    async with sem:
        try:
            comments = await gh.get_comments(repo, dup["number"])
        except GitHubError:
            comments = []
    dup["duplicate_of"] = find_original(repo, dup["number"], dup["author"], comments)


async def fetch_originals(gh, repo, numbers, sem) -> dict[int, dict]:
    async def one(n):
        async with sem:
            try:
                return n, await gh.get_issue(repo, n)
            except GitHubError:  # missing, private, or actually a pull request
                return n, None

    results = await asyncio.gather(*(one(n) for n in numbers))
    return {n: issue for n, issue in results if issue}


def to_row(repo, issue, is_duplicate, duplicate_of) -> dict:
    return {
        "repo": repo, "number": issue["number"], "title": issue["title"],
        "body": (issue["body"] or "")[:MAX_BODY], "state": issue["state"],
        "labels": issue["labels"], "is_duplicate": is_duplicate,
        "duplicate_of": duplicate_of, "github_created_at": issue["created_at"],
    }


async def save(rows: list[dict]) -> None:
    async with SessionLocal() as session:
        for i in range(0, len(rows), 200):
            stmt = insert(Issue).values(rows[i : i + 200])
            stmt = stmt.on_conflict_do_update(
                constraint="uq_issues_repo_number",
                set_={col: stmt.excluded[col] for col in UPDATE_COLUMNS},
            )
            await session.execute(stmt)
        await session.commit()


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--duplicates", type=int, default=300)
    parser.add_argument("--normal", type=int, default=600)
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    cfg = get_repo(args.repo)
    if cfg is None:
        raise SystemExit(f"{args.repo} is not in REPOS in app/config.py")

    sem = asyncio.Semaphore(5)
    async with GitHubClient() as gh:
        dups = await collect(gh, cfg.name, cfg.duplicate_label, args.duplicates, True)
        await asyncio.gather(*(resolve(gh, cfg.name, d, sem) for d in dups))
        clear = [d for d in dups if d["duplicate_of"]]
        print(f"{cfg.name}: {len(dups)} duplicates fetched, {len(clear)} with one clear original")
        if args.preview:
            for d in dups:
                target = d["duplicate_of"]
                link = f"https://github.com/{cfg.name}/issues/{target}" if target else "none or ambiguous"
                print(f"#{d['number']} {d['title'][:50]!r} -> {link}")
            return
        originals = await fetch_originals(gh, cfg.name, {d["duplicate_of"] for d in clear}, sem)
        for d in clear:
            if d["duplicate_of"] not in originals:
                d["duplicate_of"] = None
        normal = await collect(gh, cfg.name, cfg.duplicate_label, args.normal, False)

    rows = {i["number"]: to_row(cfg.name, i, False, None) for i in normal}
    rows.update({n: to_row(cfg.name, i, False, None) for n, i in originals.items()})
    rows.update({d["number"]: to_row(cfg.name, d, True, d["duplicate_of"]) for d in dups})
    await save(list(rows.values()))
    await engine.dispose()
    linked = sum(1 for d in dups if d["duplicate_of"])
    print(f"saved {len(rows)} issues: {len(dups)} duplicates ({linked} linked to an original), "
          f"{len(originals)} originals, {len(normal)} ordinary")


if __name__ == "__main__":
    asyncio.run(main())