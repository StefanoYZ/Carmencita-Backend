from concurrent.futures import ThreadPoolExecutor
import secrets

from fastapi.testclient import TestClient
import pytest

from app.main import app
from test_identity import login

pytestmark = pytest.mark.local_services


def identity(prefix):
    return {
        "username": prefix + secrets.token_hex(4),
        "password": "SyntheticLocalPassword123",
        "phone": "000" + str(secrets.randbelow(10**9)).zfill(9),
        "fullName": "Identidad sintética de pruebas",
    }


def agency(client, headers, district="Distrito de pruebas"):
    result = client.post("/api/v1/agencies", headers=headers, json={"district": district, "phone": "000000000"})
    assert result.status_code == 201
    assert result.json()["status"] == "INACTIVA"
    return result.json()["agencyId"]


def role_ids(client, headers):
    return {role["roleName"]: role["roleId"] for role in client.get("/api/v1/roles", headers=headers).json()}


def test_agency_lifecycle_scope_and_non_authenticating_driver(real_client):
    client, credentials = real_client
    root = {"Authorization": f"Bearer {login(client, credentials)}"}
    roles = role_ids(client, root)
    first = agency(client, root)
    other = agency(client, root, "Otra agencia")
    assert client.post(f"/api/v1/agencies/{first}/activate", headers=root).status_code == 409
    administrator = identity("agencyadmin")
    assert client.post(f"/api/v1/agencies/{first}/agency-admin", headers=root, json=administrator).status_code == 201
    administrator_header = {"Authorization": f"Bearer {login(client, {key: administrator[key] for key in ('username', 'password')})}"}
    assert [item["agencyId"] for item in client.get("/api/v1/agencies", headers=administrator_header).json()] == [first]
    assert client.get(f"/api/v1/agencies/{other}", headers=administrator_header).status_code == 404

    staff = identity("secretary")
    created = client.post(f"/api/v1/agencies/{first}/users", headers=administrator_header, json={**staff, "roleId": roles["SECRETARY"]})
    assert created.status_code == 201
    assert created.json()["agencyId"] == first
    assert client.post("/api/v1/auth/login", json={key: staff[key] for key in ("username", "password")}).status_code == 401
    injected_scope = client.post(f"/api/v1/agencies/{first}/users", headers=administrator_header, json={**identity("forbidden"), "roleId": roles["SECRETARY"], "agencyId": other})
    assert injected_scope.status_code == 422

    driver = client.post(f"/api/v1/agencies/{first}/users", headers=administrator_header, json={
        "fullName": "Conductor de pruebas", "phone": identity("driver")["phone"], "roleId": roles["DRIVER"],
    })
    assert driver.status_code == 201
    assert driver.json()["username"] is None
    assert driver.json()["canAuthenticate"] is False
    assert driver.json()["permissions"] == []
    assert client.post(f"/api/v1/agencies/{first}/users", headers=administrator_header, json={**identity("driver"), "roleId": roles["DRIVER"]}).status_code == 422
    assert client.post(f"/api/v1/users/{driver.json()['userId']}/roles/{roles['SECRETARY']}", headers=root).status_code == 403

    assert client.post(f"/api/v1/agencies/{first}/activate", headers=root).status_code == 200
    staff_token = login(client, {key: staff[key] for key in ("username", "password")})
    old_cookie = client.cookies.get("refresh_token")
    assert client.post(f"/api/v1/agencies/{first}/deactivate", headers=root).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {staff_token}"}).status_code == 401
    assert client.get("/api/v1/auth/me", headers=administrator_header).status_code == 200
    assert client.post(f"/api/v1/agencies/{first}/activate", headers=root).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {staff_token}"}).status_code == 401
    client.cookies.set("refresh_token", old_cookie, domain="localhost.local", path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401


def test_administrator_replacement_preserves_explicit_permission_configuration(real_client):
    client, credentials = real_client
    root = {"Authorization": f"Bearer {login(client, credentials)}"}
    roles = role_ids(client, root)
    target = agency(client, root, "Reemplazo")
    previous = identity("previous")
    assert client.post(f"/api/v1/agencies/{target}/agency-admin", headers=root, json=previous).status_code == 201
    old_access = login(client, {key: previous[key] for key in ("username", "password")})
    permission = next(item for item in client.get("/api/v1/permissions", headers=root).json() if item["permissionName"] == "USERS_READ")
    assert client.delete(f"/api/v1/roles/{roles['AGENCY_ADMIN']}/permissions/{permission['permissionId']}", headers=root).status_code == 200
    replacement = identity("replacement")
    assert client.put(f"/api/v1/agencies/{target}/agency-admin", headers=root, json=replacement).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_access}"}).status_code == 401
    fresh = login(client, {key: replacement[key] for key in ("username", "password")})
    assert "USERS_READ" not in client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {fresh}"}).json()["user"]["permissions"]


def test_agency_administrator_cannot_mutate_another_agencys_users(real_client):
    client, credentials = real_client
    root = {"Authorization": f"Bearer {login(client, credentials)}"}
    roles = role_ids(client, root)
    first, other = agency(client, root, "Alcance uno"), agency(client, root, "Alcance dos")
    administrator = identity("scoped")
    assert client.post(f"/api/v1/agencies/{first}/agency-admin", headers=root, json=administrator).status_code == 201
    outside = client.post(f"/api/v1/agencies/{other}/users", headers=root, json={**identity("outside"), "roleId": roles["SECRETARY"]})
    assert outside.status_code == 201
    actor = {"Authorization": f"Bearer {login(client, {key: administrator[key] for key in ('username', 'password')})}"}
    user_id = outside.json()["userId"]
    assert client.get(f"/api/v1/users/{user_id}", headers=actor).status_code == 404
    assert client.patch(f"/api/v1/users/{user_id}", headers=actor, json={"isActive": False}).status_code == 404
    assert client.get(f"/api/v1/users/{user_id}", headers=root).json()["isActive"] is True


def test_concurrent_agency_codes_remain_unique_and_bounded(real_client):
    client, credentials = real_client
    headers = {"Authorization": f"Bearer {login(client, credentials)}"}
    district = "Santiago de Chuco " + secrets.token_hex(6)

    def create_one(_):
        with TestClient(app, base_url="http://localhost") as worker:
            response = worker.post("/api/v1/agencies", headers=headers, json={"district": district, "phone": "000000000"})
            assert response.status_code == 201
            return response.json()["agencyCode"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(create_one, range(4)))
    assert len(set(codes)) == 4
    assert all(len(code) <= 30 for code in codes)


def test_explicit_permission_removal_wins_over_concurrent_initial_defaults(real_client):
    client, credentials = real_client
    headers = {"Authorization": f"Bearer {login(client, credentials)}"}
    target = agency(client, headers, "Defaults concurrentes")
    roles = role_ids(client, headers)
    permission = next(item for item in client.get("/api/v1/permissions", headers=headers).json() if item["permissionName"] == "USERS_READ")
    administrator = identity("concurrent")

    def assign():
        with TestClient(app, base_url="http://localhost") as worker:
            return worker.post(f"/api/v1/agencies/{target}/agency-admin", headers=headers, json=administrator).status_code

    def remove():
        with TestClient(app, base_url="http://localhost") as worker:
            return worker.delete(f"/api/v1/roles/{roles['AGENCY_ADMIN']}/permissions/{permission['permissionId']}", headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assignment, removal = pool.submit(assign), pool.submit(remove)
        assert assignment.result() == 201
        assert removal.result() == 200
    role = next(item for item in client.get("/api/v1/roles", headers=headers).json() if item["roleName"] == "AGENCY_ADMIN")
    assert "USERS_READ" not in role["permissions"]
