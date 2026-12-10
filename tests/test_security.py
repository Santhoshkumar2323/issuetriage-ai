"""Tests for the signature check and the rate limiter."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.security as security

SECRET = "It's a Secret to Everybody"
GITHUB_SIGNATURE = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"


def test_github_documented_example_is_accepted():
    assert security.verify_signature(b"Hello, World!", GITHUB_SIGNATURE, SECRET)


@pytest.mark.parametrize("payload, header, secret", [
    (b"Hello, World?", GITHUB_SIGNATURE, SECRET),    # message was changed
    (b"Hello, World!", GITHUB_SIGNATURE, "other"),   # wrong secret
    (b"Hello, World!", None, SECRET),                # no signature header
    (b"Hello, World!", GITHUB_SIGNATURE, ""),        # no secret configured
    (b"Hello, World!", "sha256=\u00fc", SECRET),     # garbage header
])
def test_bad_signatures_are_rejected(payload, header, secret):
    assert security.verify_signature(payload, header, secret) is False


class FakeRedis:
    def __init__(self):
        self.counts, self.expires = {}, {}

    async def incr(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key, seconds):
        self.expires[key] = seconds


@pytest.fixture
def redis(settings, monkeypatch):
    fake = FakeRedis()

    async def get_pool():
        return fake

    monkeypatch.setattr(security, "get_pool", get_pool)
    monkeypatch.setattr(security, "time", SimpleNamespace(time=lambda: 1_000_000.0))  # fixed minute
    return fake


async def test_rate_limit_blocks_after_the_limit(redis):
    results = [await security.allow_request("1.1.1.1") for _ in range(5)]
    assert results == [True, True, True, False, False]  # the test limit is 3 per minute
    assert await security.allow_request("2.2.2.2") is True  # another visitor is not affected
    assert len(redis.expires) == 2  # the expiry is set once per visitor


async def test_limit_by_ip_answers_429(redis):
    request = SimpleNamespace(client=SimpleNamespace(host="3.3.3.3"))
    for _ in range(3):
        await security.limit_by_ip(request)
    with pytest.raises(HTTPException) as caught:
        await security.limit_by_ip(request)
    assert caught.value.status_code == 429