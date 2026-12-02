"""Redis-backed sliding windows; keys contain HMACs rather than IPs or usernames."""

import hashlib
import hmac
from typing import Annotated
from uuid import uuid4

from fastapi import Depends

from app.core.config import get_settings
from app.core.errors import AUTH_REFRESH_UNAVAILABLE, AuthError
from app.core.redis import redis_client

FAILURE_SCRIPT = """
local now = redis.call('TIME')
local milliseconds = tonumber(now[1]) * 1000 + math.floor(tonumber(now[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', milliseconds - tonumber(ARGV[1]))
redis.call('ZADD', KEYS[1], milliseconds, ARGV[4])
redis.call('PEXPIRE', KEYS[1], ARGV[1])
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then
    redis.call('SET', KEYS[2], 'blocked', 'PX', ARGV[3])
    return tonumber(ARGV[3])
end
return 0
"""


class LoginLimiter:
    def __init__(self, client):
        self.client = client
        self.settings = get_settings()

    def keys(self, ip: str, username: str) -> tuple[str, str]:
        digest = hmac.new(
            self.settings.require_secure_secret_key().encode(),
            f"{ip}\0{username.casefold()}".encode(), hashlib.sha256,
        ).hexdigest()
        return f"limits:login:{digest}:failures", f"limits:login:{digest}:pause"

    @staticmethod
    def reject(milliseconds: int) -> None:
        if milliseconds > 0:
            seconds = max(1, (milliseconds + 999) // 1000)
            raise AuthError(
                "RATE_LIMITED", "Demasiados intentos. Intenta nuevamente más tarde.",
                status_code=429, headers={"Retry-After": str(seconds)},
            )

    async def check(self, ip: str, username: str) -> None:
        try:
            remaining = await self.client.pttl(self.keys(ip, username)[1])
        except Exception as exc:
            raise AuthError(AUTH_REFRESH_UNAVAILABLE, "La autenticación no está disponible temporalmente.", status_code=503) from exc
        self.reject(remaining)

    async def record_failure(self, ip: str, username: str) -> None:
        try:
            remaining = await self.client.eval(
                FAILURE_SCRIPT, 2, *self.keys(ip, username),
                self.settings.login_failure_window_seconds * 1000,
                self.settings.login_failure_limit,
                self.settings.login_pause_seconds * 1000, str(uuid4()),
            )
        except Exception as exc:
            raise AuthError(AUTH_REFRESH_UNAVAILABLE, "La autenticación no está disponible temporalmente.", status_code=503) from exc
        self.reject(remaining)


async def get_login_limiter():
    async with redis_client() as client:
        yield LoginLimiter(client)


LoginRateLimit = Annotated[LoginLimiter, Depends(get_login_limiter)]
