from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.modules.clients.schemas import valid_ruc
from test_agencies import agency, identity, role_ids
from test_identity import login

pytestmark = pytest.mark.local_services


def payload(document="00000001"):
    return {"documentType": "DNI", "documentNumber": document, "fullName": "Cliente sintético", "phone": "000000000"}


def test_clients_create_duplicate_update_and_manual_fallback(real_client):
    client, credentials = real_client
    headers = {"Authorization": f"Bearer {login(client, credentials)}"}
    created = client.post("/api/v1/clients", headers=headers, json=payload())
    assert created.status_code == 201
    client_id = created.json()["clientId"]
    assert client.post("/api/v1/clients", headers=headers, json={**payload(), "fullName": "No sobrescribir"}).status_code == 409
    found = client.post("/api/v1/clients/search", headers=headers, json={"documentType": "DNI", "documentNumber": "00000001"})
    assert found.json()["fullName"] == "Cliente sintético"
    assert client.patch(f"/api/v1/clients/{client_id}", headers=headers, json={"fullName": "Actualizado", "phone": "000000002", "email": None}).status_code == 200
    assert client.patch(f"/api/v1/clients/{client_id}", headers=headers, json={"fullName": " ", "phone": None}).status_code == 422
    assert client.post("/api/v1/clients/identity-lookup", headers=headers, json={"dni": "00000001"}).status_code == 503
    # Missing provider credentials do not block manual registration.
    assert client.post("/api/v1/clients", headers=headers, json=payload("00000002")).status_code == 201
    ruc = next("2000000000" + str(digit) for digit in range(10) if valid_ruc("2000000000" + str(digit)))
    assert client.post("/api/v1/clients", headers=headers, json={**payload(), "documentType": "RUC", "documentNumber": ruc}).status_code == 201
    assert client.post("/api/v1/clients/search", json={"documentType": "DNI", "documentNumber": "00000001"}).status_code == 401


def test_secretary_requires_explicit_permissions_and_active_agency(real_client):
    client, credentials = real_client
    root = {"Authorization": f"Bearer {login(client, credentials)}"}
    roles = role_ids(client, root)
    target = agency(client, root)
    assert client.post(f"/api/v1/agencies/{target}/agency-admin", headers=root, json=identity("admin")).status_code == 201
    staff = identity("secretary")
    assert client.post(f"/api/v1/agencies/{target}/users", headers=root, json={**staff, "roleId": roles["SECRETARY"]}).status_code == 201
    assert client.post(f"/api/v1/agencies/{target}/activate", headers=root).status_code == 200
    actor = {"Authorization": f"Bearer {login(client, {key: staff[key] for key in ('username', 'password')})}"}
    assert client.post("/api/v1/clients", headers=actor, json=payload()).status_code == 403
    permissions = client.get("/api/v1/permissions", headers=root).json()
    for permission in permissions:
        if permission["permissionName"] in {"CLIENTS_READ", "CLIENTS_CREATE", "CLIENTS_UPDATE", "DESTINATIONS_READ"}:
            assert permission["assignableRoles"] == ["SECRETARY"]
            assert client.put(f"/api/v1/roles/{roles['SECRETARY']}/permissions/{permission['permissionId']}", headers=root).status_code == 200
            assert client.put(f"/api/v1/roles/{roles['LOADER']}/permissions/{permission['permissionId']}", headers=root).status_code == 403
    assert client.post("/api/v1/clients", headers=actor, json=payload()).status_code == 201
    inactive = agency(client, root, "Inactiva")
    destinations = client.get("/api/v1/destinations", headers=actor)
    assert destinations.status_code == 200
    assert [item["agencyId"] for item in destinations.json()] == [target]
    assert inactive not in [item["agencyId"] for item in destinations.json()]
    assert set(destinations.json()[0]) == {"agencyId", "agencyCode", "district", "province", "department"}
    assert client.post(f"/api/v1/agencies/{target}/deactivate", headers=root).status_code == 200
    assert client.post("/api/v1/clients", headers=actor, json=payload("00000002")).status_code == 401


def test_concurrent_duplicate_document_has_exactly_one_winner(real_client):
    client, credentials = real_client
    headers = {"Authorization": f"Bearer {login(client, credentials)}"}

    def create_one(_):
        with TestClient(app, base_url="http://localhost") as worker:
            return worker.post("/api/v1/clients", headers=headers, json=payload()).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(create_one, range(4)))
    assert sorted(statuses) == [201, 409, 409, 409]
