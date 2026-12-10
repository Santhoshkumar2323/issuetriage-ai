import re
from enum import Enum

from pydantic import BaseModel, Field, field_validator


class IssueType(str, Enum):
    bug = "bug"
    feature = "feature"
    question = "question"


class Priority(str, Enum):
    P0 = "P0"  # production down, security, data loss
    P1 = "P1"  # serious bug, affects many users
    P2 = "P2"  # normal bug or useful feature
    P3 = "P3"  # minor or cosmetic


class DuplicateMatch(BaseModel):
    checked: bool                    # False if the repo has no stored history
    is_duplicate: bool = False
    of_issue: int | None = None      # number of the matching older issue
    score: float | None = None       # similarity from 0 to 1
    reason: str | None = None        # why the check was skipped


class LLMTriage(BaseModel):
    """Exactly what we ask the LLM to return. Every field is size-limited."""

    type: IssueType
    priority: Priority
    missing_info: list[str] = Field(default_factory=list, max_length=6)
    files_mentioned: list[str] = Field(default_factory=list, max_length=10)
    summary: str = Field(max_length=200)
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("missing_info", "files_mentioned")
    @classmethod
    def short_items(cls, items: list[str]) -> list[str]:
        return [item.strip()[:120] for item in items]


class TriageResult(LLMTriage):
    """The LLM's answer plus the duplicate check, which we add ourselves."""

    duplicate: DuplicateMatch


class WebhookIssue(BaseModel):
    number: int
    title: str
    body: str | None = None


class WebhookRepo(BaseModel):
    full_name: str


class WebhookPayload(BaseModel):
    action: str
    issue: WebhookIssue
    repository: WebhookRepo


ISSUE_URL = re.compile(
    r"^https?://github\.com/([\w.-]+)/([\w.-]+)/issues/(\d+)/?(?:[?#].*)?$"
)


class TriageUrlRequest(BaseModel):
    url: str

    @field_validator("url")
    @classmethod
    def must_be_issue_url(cls, value: str) -> str:
        value = value.strip()
        if "/pull/" in value:
            raise ValueError("Pull request links are not supported, paste an issue link")
        if not ISSUE_URL.match(value):
            raise ValueError("Not a GitHub issue link")
        return value

    def parse(self) -> tuple[str, int]:
        match = ISSUE_URL.match(self.url)
        return f"{match.group(1)}/{match.group(2)}", int(match.group(3))


class TriageResponse(BaseModel):
    repo: str
    issue_number: int
    title: str
    result: TriageResult
    provider: str        # which LLM answered: "groq" or "gemini"
    latency_ms: int