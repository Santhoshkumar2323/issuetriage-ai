from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import ValidationError

from app.config import get_settings, post_repo_set
from app.jobs import enqueue_triage
from app.schemas import WebhookPayload
from app.security import verify_signature

router = APIRouter()


@router.post("/webhook", status_code=202)
async def webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(None),
    x_github_event: str | None = Header(None),
    x_github_delivery: str | None = Header(None),
):
    payload = await request.body()
    if not verify_signature(payload, x_hub_signature_256, get_settings().github_webhook_secret):
        raise HTTPException(401, "Invalid signature")
    if x_github_event == "ping":
        return {"status": "pong"}
    if x_github_event != "issues":
        return {"status": "ignored", "reason": f"event {x_github_event}"}
    try:
        data = WebhookPayload.model_validate_json(payload)
    except ValidationError:
        raise HTTPException(422, "Unexpected payload")
    if data.action != "opened":
        return {"status": "ignored", "reason": f"action {data.action}"}
    repo = data.repository.full_name
    if repo.lower() not in post_repo_set():
        return {"status": "ignored", "reason": "repo not enabled"}
    if not x_github_delivery:
        raise HTTPException(400, "Missing X-GitHub-Delivery header")
    job_id = await enqueue_triage(repo, data.issue.number, post=True, delivery_id=x_github_delivery)
    if job_id is None:
        return {"status": "duplicate_delivery"}
    return {"status": "queued", "job_id": job_id}