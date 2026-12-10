import hashlib
import hmac
import time

from fastapi import HTTPException, Request

from app.config import get_settings
from app.jobs import get_pool


def verify_signature(payload: bytes, signature_header: str | None, secret: str) -> bool:
    if not secret or not signature_header:
        return False
    digest = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={digest}".encode(), signature_header.encode())


async def allow_request(identity: str) -> bool:
    pool = await get_pool()
    key = f"rate:{identity}:{int(time.time() // 60)}"
    count = await pool.incr(key)
    if count == 1:
        await pool.expire(key, 70)
    return count <= get_settings().rate_limit_per_minute


async def limit_by_ip(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    if not await allow_request(ip):
        raise HTTPException(429, "Too many requests, please try again in a minute")