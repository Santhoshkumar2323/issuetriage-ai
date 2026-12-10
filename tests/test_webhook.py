"""Tests for the /webhook route, with the queue replaced by a fake."""
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

import app.webhook as webhook
from app.main import app as fastapi_app


def sign(payload: bytes, secret: str = "test-secret") -> str:
    return "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


def issue(action="opened", repo="owner/playground", number=7) -> bytes:
    body = {"action": action, "repository": {"full_name": repo},
            "issue": {"number": number, "title": "Upload fails", "body": None}}
    return json.dumps(body).encode()


@pytest.fixture
def client(settings, monkeypatch):
    seen, queued = set(), []

    async def fake_enqueue(repo, number, post=False, delivery_id=None):
        if delivery_id in seen:  # same rule as the real queue: a delivery counts once
            return None
        seen.add(delivery_id)
        queued.append((repo, number, post))
        return "job-1"

    monkeypatch.setattr(webhook, "enqueue_triage", fake_enqueue)
    test_client = TestClient(fastapi_app)
    test_client.queued = queued
    return test_client


def send(client, payload, sig="auto", event="issues", delivery="d-1"):
    headers = {"X-GitHub-Event": event, "Content-Type": "application/json"}
    headers["X-Hub-Signature-256"] = sign(payload) if sig == "auto" else sig
    if delivery:
        headers["X-GitHub-Delivery"] = delivery
    return client.post("/webhook", content=payload, headers=headers)


def test_valid_webhook_is_queued_for_posting(client):
    response = send(client, issue())
    assert (response.status_code, response.json()["status"]) == (202, "queued")
    assert client.queued == [("owner/playground", 7, True)]


def test_repeated_delivery_is_queued_once(client):
    send(client, issue())
    assert send(client, issue()).json() == {"status": "duplicate_delivery"}
    assert len(client.queued) == 1


@pytest.mark.parametrize("sig", ["sha256=" + "0" * 64, "", sign(b"another body")])
def test_bad_signature_is_rejected_and_nothing_is_queued(client, sig):
    assert send(client, issue(), sig=sig).status_code == 401
    assert client.queued == []


@pytest.mark.parametrize("event", ["push", "issue_comment"])
def test_other_events_are_ignored(client, event):
    assert send(client, issue(), event=event).json() == {"status": "ignored", "reason": f"event {event}"}
    assert client.queued == []


def test_ping_gets_pong(client):
    assert send(client, issue(), event="ping").json() == {"status": "pong"}


def test_other_actions_and_repos_are_ignored(client):
    assert send(client, issue(action="labeled")).json()["reason"] == "action labeled"
    assert send(client, issue(repo="someone/else"), delivery="d-2").json()["reason"] == "repo not enabled"
    assert client.queued == []


def test_missing_delivery_header_and_bad_json(client):
    assert send(client, issue(), delivery=None).status_code == 400
    assert send(client, b"not json", delivery="d-3").status_code == 422