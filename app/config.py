from functools import lru_cache

from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class RepoConfig(BaseModel):
    """One GitHub repo we read issues from, and what it calls its duplicate label."""

    name: str
    duplicate_label: str


REPOS = [
    RepoConfig(name="microsoft/vscode-cpptools", duplicate_label="duplicate"),
    RepoConfig(name="microsoft/vscode", duplicate_label="*duplicate"),
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str

    github_token: str = ""
    github_webhook_secret: str = ""
    github_api_url: str = "https://api.github.com"

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    gemini_api_key: str = ""
    gemini_llm_model: str = "gemini-2.5-flash"
    gemini_embed_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    llm_timeout_seconds: float = 30.0

    similarity_threshold: float = 0.80
    candidate_threshold: float = 0.80
    verify_enabled: bool = True
    verify_min_confidence: float = 0.7    
    min_confidence: float = 0.60
    dry_run: bool = True
    max_jobs: int = 4
    max_job_tries: int = 3
    rate_limit_per_minute: int = 10
    post_repos: str = ""  


@lru_cache
def get_settings() -> Settings:
    return Settings()


def get_repo(name: str) -> RepoConfig | None:
    """Find a repo in REPOS by name, ignoring upper/lower case."""
    for repo in REPOS:
        if repo.name.lower() == name.lower():
            return repo
    return None

def post_repo_set() -> set[str]:
    return {r.strip().lower() for r in get_settings().post_repos.split(",") if r.strip()}