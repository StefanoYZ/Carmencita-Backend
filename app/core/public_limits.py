import hashlib
import hmac
import secrets

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import AuthError
from app.core.redis import redis_client

SLIDING_WINDOW = """
local time = redis.call('TIME')
local now = tonumber(time[1]) * 1000 + math.floor(tonumber(time[2]) / 1000)
local window = tonumber(ARGV[1])
local maximum = tonumber(ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
if redis.call('ZCARD', KEYS[1]) >= maximum then
    local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
    return {0, math.max(1, math.ceil((tonumber(oldest[2]) + window - now) / 1000))}
end
redis.call('ZADD', KEYS[1], now, ARGV[3])
redis.call('PEXPIRE', KEYS[1], window)
return {1, 0}
"""


async def enforce_public_limit(request: Request, scope: str, *, limit: int, window: int) -> None:
    # Never trust X-Forwarded-For in application code. Configure trusted proxies at the ASGI server.
    ip = request.client.host if request.client else "unknown"
    await enforce_subject_limit(scope, ip, limit=limit, window=window)


async def enforce_subject_limit(scope: str, subject: str, *, limit: int, window: int) -> None:
    settings = get_settings()
    digest = hmac.new(settings.require_secure_secret_key().encode(), subject.encode(), hashlib.sha256).hexdigest()
    try:
        async with redis_client() as redis:
            allowed, retry = await redis.eval(
                SLIDING_WINDOW, 1, f"limits:public:{scope}:{digest}", window * 1000, limit, secrets.token_hex(16),
            )
    except Exception:
        raise AuthError("RATE_LIMIT_UNAVAILABLE", "El control de solicitudes no está disponible. Reintenta más tarde.", status_code=503) from None
    if not allowed:
        raise AuthError("RATE_LIMIT_EXCEEDED", "Se alcanzó el límite temporal de solicitudes.", status_code=429, headers={"Retry-After": str(retry)})
