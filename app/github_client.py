import asyncio
import time
from datetime import datetime

import httpx

from app.config import get_settings


class GitHubError(Exception):
    """A problem talking to GitHub, with an HTTP-style status and a plain message."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def parse_issue(raw: dict) -> dict:
    created = raw.get("created_at")
    return {
        "number": raw["number"],
        "title": raw.get("title") or "",
        "body": raw.get("body"),
        "state": raw.get("state", "open"),
        "state_reason": raw.get("state_reason"),
        "state_reason": raw.get("state_reason"),
        "author": (raw.get("user") or {}).get("login"),        
        "labels": [x["name"] for x in raw.get("labels", []) if isinstance(x, dict)],
        "created_at": datetime.fromisoformat(created.replace("Z", "+00:00")) if created else None,
    }


def _rate_limit_wait(resp: httpx.Response) -> int | None:
    retry_after = resp.headers.get("retry-after")
    if retry_after and retry_after.isdigit():
        return min(int(retry_after), 60)
    if resp.headers.get("x-ratelimit-remaining") == "0":
        reset = int(resp.headers.get("x-ratelimit-reset", "0"))
        return max(1, min(reset - int(time.time()), 90))
    return None


class GitHubClient:
    def __init__(self) -> None:
        s = get_settings()
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if s.github_token:
            headers["Authorization"] = f"Bearer {s.github_token}"
        self._http = httpx.AsyncClient(base_url=s.github_api_url, headers=headers, timeout=20)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "GitHubClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        for attempt in range(3):
            try:
                resp = await self._http.request(method, path, **kwargs)
            except httpx.TransportError as exc:
                if attempt == 2:
                    raise GitHubError(503, f"Could not reach GitHub: {type(exc).__name__}")
                await asyncio.sleep(2**attempt)
                continue
            if resp.status_code in (403, 429):
                wait = _rate_limit_wait(resp)
                if wait is not None:
                    if attempt == 2:
                        raise GitHubError(429, "GitHub rate limit reached, try again later")
                    await asyncio.sleep(wait)
                    continue
            if resp.status_code >= 500 and attempt < 2:
                await asyncio.sleep(2**attempt)
                continue
            if resp.status_code == 404:
                raise GitHubError(404, "Not found, or the repo is private")
            if resp.status_code >= 400:
                raise GitHubError(resp.status_code, resp.text[:200])
            return resp
        raise GitHubError(503, "GitHub did not respond")

    async def get_issue(self, repo: str, number: int) -> dict:
        raw = (await self._request("GET", f"/repos/{repo}/issues/{number}")).json()
        if "pull_request" in raw:
            raise GitHubError(400, "That link is a pull request, not an issue")
        return parse_issue(raw)

    async def list_issues(
        self, repo: str, page: int, label: str | None = None, state: str = "closed"
    ) -> list[dict]:
        params = {"state": state, "per_page": 100, "page": page, "sort": "created", "direction": "desc"}
        if label:
            params["labels"] = label
        raw = (await self._request("GET", f"/repos/{repo}/issues", params=params)).json()
        return [parse_issue(item) for item in raw if "pull_request" not in item]

    async def get_comments(self, repo: str, number: int, limit: int = 30) -> list[dict]:
        resp = await self._request(
            "GET", f"/repos/{repo}/issues/{number}/comments", params={"per_page": limit}
        )
        return [
            {"user": (c.get("user") or {}).get("login"), "body": c.get("body") or ""}
            for c in resp.json()
        ]

    async def get_timeline(self, repo: str, number: int) -> list[dict]:
        resp = await self._request(
            "GET", f"/repos/{repo}/issues/{number}/timeline", params={"per_page": 100}
        )
        return resp.json()

    async def post_comment(self, repo: str, number: int, body: str) -> None:
        await self._request("POST", f"/repos/{repo}/issues/{number}/comments", json={"body": body})

    async def add_labels(self, repo: str, number: int, labels: list[str]) -> None:
        await self._request("POST", f"/repos/{repo}/issues/{number}/labels", json={"labels": labels})