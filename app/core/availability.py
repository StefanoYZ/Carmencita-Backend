"""Dependency checks are opt-in probes, never part of the cheap liveness path."""
import asyncio

import psycopg

from app.core.config import get_settings
from app.core.redis import redis_client


def _database_ready() -> bool:
    settings = get_settings()
    if not settings.database_url:
        return False
    dsn = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(
        dsn, connect_timeout=3, options="-c statement_timeout=2000", autocommit=True,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            return cursor.fetchone() == (1,)


async def database_ready() -> bool:
    # psycopg's async connection is incompatible with Windows' Proactor loop.
    # The worker also has driver-level connect/query deadlines.
    return await asyncio.to_thread(_database_ready)


async def redis_ready() -> bool:
    async with redis_client() as client:
        return bool(await client.ping())


async def _bounded(check) -> bool:
    try:
        async with asyncio.timeout(get_settings().readiness_timeout_seconds):
            return bool(await check())
    except Exception:
        # Never expose exception strings: driver errors can contain DSNs/secrets.
        return False


async def readiness() -> dict:
    database, redis = await asyncio.gather(_bounded(database_ready), _bounded(redis_ready))
    return {
        "status": "ready" if database and redis else "unavailable",
        "components": {"database": "up" if database else "down", "redis": "up" if redis else "down"},
    }
