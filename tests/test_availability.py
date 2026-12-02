import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core import availability
from app.core.config import get_settings
from app.main import app


@pytest.mark.parametrize("database,redis,status", [(True, True, 200), (False, True, 503), (True, False, 503), (False, False, 503)])
def test_readiness_checks_both_dependencies_without_leaking_details(monkeypatch,database,redis,status):
    async def db(): return database
    async def cache(): return redis
    monkeypatch.setattr(availability, "database_ready", db)
    monkeypatch.setattr(availability, "redis_ready", cache)
    with TestClient(app) as client:
        result = client.get("/ready")
    assert result.status_code == status and result.headers["cache-control"] == "no-store"
    assert result.json()["components"] == {"database": "up" if database else "down", "redis": "up" if redis else "down"}


def test_probe_exceptions_are_redacted_and_liveness_never_queries_dependencies(monkeypatch):
    async def broken():
        raise RuntimeError("synthetic-secret-that-must-not-be-returned")
    monkeypatch.setattr(availability, "database_ready", broken)
    monkeypatch.setattr(availability, "redis_ready", broken)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        head = client.head("/health")
        assert head.status_code == 200 and head.content == b""
        result = client.get("/ready")
    assert result.status_code == 503
    assert "synthetic-secret" not in result.text


def test_readiness_times_out_without_waiting_for_a_stuck_dependency(monkeypatch):
    async def blocked(): await asyncio.Event().wait()
    monkeypatch.setattr(availability, "database_ready", blocked)
    monkeypatch.setattr(availability, "redis_ready", blocked)
    monkeypatch.setattr(get_settings(), "readiness_timeout_seconds", .01)
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 503
