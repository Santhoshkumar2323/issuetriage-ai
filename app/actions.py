from sqlalchemy import select

from app.config import get_settings, post_repo_set
from app.github_client import GitHubClient
from app.models import SessionLocal, TriageLog
from app.schemas import TriageResult

TYPE_LABELS = {"bug": "bug", "feature": "enhancement", "question": "question"}
REPRO_ITEMS = {"steps to reproduce", "error message or log"}


def is_confident(result: TriageResult) -> bool:
    return result.confidence >= get_settings().min_confidence


def build_labels(result: TriageResult) -> list[str]:
    if not is_confident(result):
        return ["needs-human-triage"]  # a human decides instead of a shaky guess
    labels = [TYPE_LABELS[result.type.value], result.priority.value]
    if result.type.value == "bug" and REPRO_ITEMS & set(result.missing_info):
        labels.append("needs-repro")
    if result.duplicate.is_duplicate:
        labels.append("possible-duplicate")
    return labels


def build_comment(result: TriageResult) -> str:
    lines = [
        "Thanks for the report! Automated triage by IssueTriage AI:",
        "",
        f"- Type: {result.type.value}",
        f"- Priority: {result.priority.value}",
    ]
    dup = result.duplicate
    if dup.is_duplicate:
        lines.append(f"- Possible duplicate of #{dup.of_issue} (similarity {dup.score:.2f})")
    if result.missing_info:
        lines += ["", "To help us look into this, please add:"]
        lines += [f"- {item}" for item in result.missing_info]
    lines += ["", "_This comment was generated automatically and may be wrong. A maintainer will review it._"]
    return "\n".join(lines)


async def already_posted(repo: str, number: int) -> bool:
    async with SessionLocal() as session:
        found = await session.scalar(
            select(TriageLog.id)
            .where(TriageLog.repo == repo, TriageLog.issue_number == number, TriageLog.posted.is_(True))
            .limit(1)
        )
    return found is not None


async def apply(gh: GitHubClient, repo: str, number: int, result: TriageResult, post: bool) -> dict:
    comment = build_comment(result) if is_confident(result) else None
    plan = {"labels": build_labels(result), "comment": comment, "posted": False, "note": None}
    if not post:
        plan["note"] = "read-only mode, nothing posted"
    elif repo.lower() not in post_repo_set():
        plan["note"] = "repo is not in POST_REPOS, nothing posted"
    elif get_settings().dry_run:
        plan["note"] = "dry run is on, nothing posted"
    elif await already_posted(repo, number):
        plan["note"] = "this issue was already triaged, nothing posted"
    else:
        if comment:
            await gh.post_comment(repo, number, comment)
        await gh.add_labels(repo, number, plan["labels"])
        plan["posted"] = True
    return plan