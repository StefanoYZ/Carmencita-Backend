from datetime import UTC, datetime
import secrets

import pytest
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.security import hash_password
from app.modules.identity.models import InternalUser, Role
from scripts.apply_schema import apply_schema
from scripts.local_services import ROOT

pytestmark = pytest.mark.local_services


def login(client, credentials):
    response = client.post("/api/v1/auth/login", json=credentials)
    assert response.status_code == 200
    return response.json()["accessToken"]


def test_real_schema_runner_is_reentrant(real_client):
    apply_schema(ROOT / "sql")
    apply_schema(ROOT / "sql")
    with get_session_factory()() as session:
        versions = session.execute(text("SELECT version FROM schema_version ORDER BY version")).scalars().all()
    expected = [int(path.name.split("_")[0]) for path in sorted((ROOT / "sql").glob("*.sql"))]
    assert versions == expected


def test_real_login_refresh_logout(real_client):
    client, credentials = real_client
    access = login(client, credentials)
    original_cookie = client.cookies.get("refresh_token")
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code == 200
    refreshed = client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    assert client.cookies.get("refresh_token") != original_cookie
    assert refreshed.json()["accessToken"] != access
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.cookies.get("refresh_token") is None


def test_real_lua_reuse_revokes_the_successor(real_client):
    client, credentials = real_client
    login(client, credentials)
    original = client.cookies.get("refresh_token")
    assert client.post("/api/v1/auth/refresh").status_code == 200
    successor = client.cookies.get("refresh_token")
    client.cookies.set("refresh_token", original, domain="localhost.local", path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401
    client.cookies.set("refresh_token", successor, domain="localhost.local", path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401
    assert client.cookies.get("refresh_token") is None


def test_old_access_cannot_revive_after_deactivation_and_reactivation(real_client):
    client, credentials = real_client
    now = datetime.now(UTC)
    staff_password = secrets.token_urlsafe(16)
    with get_session_factory()() as session:
        agency_id = session.execute(text(
            "INSERT INTO agencies (agency_code,district,phone,status) "
            "VALUES ('AG_TEST_REVOCATION','Pruebas','000000002','ACTIVA') RETURNING agency_id"
        )).scalar_one()
        role = session.scalar(select(Role).where(Role.role_name == "SECRETARY"))
        user = InternalUser(
            username="teststaff", full_name="Personal de prueba", phone="000000003",
            password_hash=hash_password(staff_password), agency_id=agency_id,
            role=role, created_at=now, updated_at=now,
        )
        session.add(user)
        session.commit()
        user_id = user.user_id
    old_access = login(client, {"username": "teststaff", "password": staff_password})
    root_access = login(client, credentials)
    headers = {"Authorization": f"Bearer {root_access}"}
    assert client.patch(f"/api/v1/users/{user_id}", headers=headers, json={"isActive": False}).status_code == 200
    assert client.patch(f"/api/v1/users/{user_id}", headers=headers, json={"isActive": True}).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_access}"}).status_code == 401
    fresh_access = login(client, {"username": "teststaff", "password": staff_password})
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {fresh_access}"}).status_code == 200


def test_real_failed_login_limiter_has_retry_after(real_client):
    client, _ = real_client
    username = "missing" + secrets.token_hex(6)
    limit = get_settings().login_failure_limit
    for _ in range(limit - 1):
        assert client.post("/api/v1/auth/login", json={"username": username, "password": "wrong"}).status_code == 401
    response = client.post("/api/v1/auth/login", json={"username": username, "password": "wrong"})
    assert response.status_code == 429
    assert 0 < int(response.headers["retry-after"]) <= get_settings().login_pause_seconds
    assert client.post("/api/v1/auth/login", json={"username": username, "password": "wrong"}).status_code == 429
