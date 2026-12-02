from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.database import get_session_factory
from app.core.security import verify_password
from app.main import app
from app.modules.clients.models import Client
from app.modules.shipments.models import Shipment, ShipmentEvent
from app.modules.shipments.service import expire_pending
from test_agencies import identity, role_ids
from test_identity import login
from test_quotes import setup_route

pytestmark = pytest.mark.local_services


def setup_shipments(real_client):
    client, credentials = real_client
    headers = {"Authorization": f"Bearer {login(client, credentials)}"}
    tariff, cargo = setup_route(client, headers)
    assert client.post("/api/v1/tariffs", headers=headers, json=tariff).status_code == 201
    return client, headers, {
        **cargo, "contentType": "OTROS", "description": "Paquete sintético",
        "baseOrientation": "LARGO_ANCHO", "deliveryPin": "1234",
        "collectionMode": "DESTINATION", "requestKey": str(uuid4()),
    }


def person():
    return {
        "documentType": "DNI", "documentNumber": "00" + str(secrets.randbelow(1000000)).zfill(6),
        "fullName": "Persona sintética", "phone": "000000000",
    }


def create_internal_payload(client, headers, cargo):
    people = [person(), person()]
    ids = []
    for entry in people:
        created = client.post("/api/v1/clients", headers=headers, json=entry)
        assert created.status_code == 201
        ids.append(created.json()["clientId"])
    return {**cargo, "senderClientId": ids[0], "receiverClientId": ids[1]}


def public_payload(cargo):
    return {**cargo, "sender": person(), "receiver": person(), "privacyAccepted": True, "privacyNoticeVersion": "2026-12-02"}


def preregister(client, cargo):
    payload = public_payload(cargo)
    created = client.post("/api/v1/public/pre-registrations", json=payload)
    assert created.status_code == 201
    with get_session_factory()() as session:
        shipment_id = session.scalar(select(Shipment.shipment_id).where(Shipment.pre_registration_code == created.json()["preRegistrationCode"]))
    return payload, shipment_id, created


def test_cod_admission_code_snapshot_hash_idempotency_and_database_guards(real_client):
    client, headers, cargo = setup_shipments(real_client)
    payload = create_internal_payload(client, headers, cargo)
    created = client.post("/api/v1/shipments/cash-on-delivery", headers=headers, json=payload)
    assert created.status_code == 201
    data = created.json()
    assert data["shipmentStatus"] == "REGISTRADA"
    assert data["shipmentCode"].startswith("L")
    assert data["priceLocked"] is False
    assert data["preRegisteredAt"] is None
    assert "securityPassword" not in data and "deliveryPin" not in data
    repeated = client.post("/api/v1/shipments/cash-on-delivery", headers=headers, json=payload)
    assert repeated.json()["shipmentId"] == data["shipmentId"]
    assert client.post("/api/v1/shipments/cash-on-delivery", headers=headers, json={**payload, "description": "Otra solicitud"}).status_code == 409
    with get_session_factory()() as session:
        shipment = session.get(Shipment, data["shipmentId"])
        assert verify_password("1234", shipment.security_password)
        sender = session.get(Client, shipment.sender_client_id)
        sender.phone = "000000002"
        session.commit()
        assert session.get(Shipment, shipment.shipment_id).sender_phone == "000000000"
        assert len(list(session.scalars(select(ShipmentEvent)))) == 1
        with pytest.raises(IntegrityError):
            session.execute(text("UPDATE shipments SET shipment_code='L999999999' WHERE shipment_id=:id"), {"id": shipment.shipment_id})
            session.commit()
        session.rollback()
    assert client.post(f"/api/v1/shipments/{data['shipmentId']}/cancel", headers=headers, json={"reasonCode": "ANULADO_SECRETARIA"}).status_code == 409


def test_public_preregistration_minimal_dto_no_master_overwrite_and_cod_admission(real_client):
    client, headers, cargo = setup_shipments(real_client)
    person_payload = person()
    stored = client.post("/api/v1/clients", headers=headers, json=person_payload).json()
    payload = {**public_payload(cargo), "sender": {**person_payload, "fullName": "No sobrescribir", "phone": "000000002"}}
    created = client.post("/api/v1/public/pre-registrations", json=payload)
    assert created.status_code == 201
    assert set(created.json()) == {"preRegistrationCode", "expiresAt", "total", "currency"}
    repeated = client.post("/api/v1/public/pre-registrations", json=payload)
    assert repeated.json() == created.json()
    with get_session_factory()() as session:
        shipment = session.scalar(select(Shipment).where(Shipment.pre_registration_code == created.json()["preRegistrationCode"]))
        assert shipment.shipment_code is None
        assert shipment.sender_phone == "000000002"
        assert session.get(Client, stored["clientId"]).full_name == person_payload["fullName"]
        shipment_id = shipment.shipment_id
    accepted = client.post(f"/api/v1/shipments/{shipment_id}/admit", headers=headers)
    assert accepted.status_code == 200
    assert accepted.json()["shipmentCode"] is not None
    assert accepted.json()["collectionMode"] == "DESTINATION"
    assert client.post(f"/api/v1/shipments/{shipment_id}/admit", headers=headers).status_code == 409


def test_cancellation_three_days_inactive_agency_and_fifteen_day_expiration(real_client):
    client, headers, cargo = setup_shipments(real_client)
    _, shipment_id, _ = preregister(client, cargo)
    cancel = {"reasonCode": "ANULADO_SECRETARIA"}
    assert client.post(f"/api/v1/shipments/{shipment_id}/cancel", headers=headers, json=cancel).status_code == 409
    with get_session_factory()() as session:
        session.get(Shipment, shipment_id).pre_registered_at = datetime.now(UTC) - timedelta(days=4)
        session.commit()
    assert client.post(f"/api/v1/shipments/{shipment_id}/cancel", headers=headers, json=cancel).json()["shipmentStatus"] == "ANULADA"
    _, expired_id, _ = preregister(client, {**cargo, "requestKey": str(uuid4())})
    with get_session_factory()() as session:
        session.get(Shipment, expired_id).pre_registered_at = datetime.now(UTC) - timedelta(days=16)
        session.commit()
        assert expire_pending(session) == 1
        assert expire_pending(session) == 0
    assert client.get(f"/api/v1/shipments/{expired_id}", headers=headers).json()["cancellationReasonCode"] == "PRE_REGISTRO_VENCIDO"
    _, inactive_id, _ = preregister(client, {**cargo, "requestKey": str(uuid4())})
    assert client.post(f"/api/v1/agencies/{cargo['destinationAgencyId']}/deactivate", headers=headers).status_code == 200
    assert client.get(f"/api/v1/shipments/{inactive_id}", headers=headers).json()["agenciesActive"] is False
    assert client.post(f"/api/v1/shipments/{inactive_id}/admit", headers=headers).status_code == 409
    assert client.post(f"/api/v1/shipments/{inactive_id}/cancel", headers=headers, json={
        "reasonCode": "ANULADO_AGENCIA_INACTIVA", "customerDeclinesAgencyChange": True,
    }).json()["shipmentStatus"] == "ANULADA"


def test_concurrent_retries_create_only_one_shipment(real_client):
    client, headers, cargo = setup_shipments(real_client)
    payload = create_internal_payload(client, headers, cargo)

    def create_one(_):
        with TestClient(app, base_url="http://localhost") as worker:
            result = worker.post("/api/v1/shipments/cash-on-delivery", headers=headers, json=payload)
            assert result.status_code == 201
            return result.json()["shipmentId"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        ids = list(pool.map(create_one, range(3)))
    assert len(set(ids)) == 1


def test_destination_secretary_cannot_edit_origin_or_read_unrelated_shipments(real_client):
    client, headers, cargo = setup_shipments(real_client)
    payload = create_internal_payload(client, headers, cargo)
    shipment = client.post("/api/v1/shipments/cash-on-delivery", headers=headers, json=payload).json()
    roles = role_ids(client, headers)
    secretary = identity("destsecretary")
    assert client.post(f"/api/v1/agencies/{cargo['destinationAgencyId']}/users", headers=headers, json={**secretary, "roleId": roles["SECRETARY"]}).status_code == 201
    for permission in client.get("/api/v1/permissions", headers=headers).json():
        if permission["permissionName"] in {"SHIPMENTS_READ", "SHIPMENTS_UPDATE", "SHIPMENTS_CREATE"}:
            assert client.put(f"/api/v1/roles/{roles['SECRETARY']}/permissions/{permission['permissionId']}", headers=headers).status_code == 200
    actor = {"Authorization": f"Bearer {login(client, {key: secretary[key] for key in ('username', 'password')})}"}
    assert client.get(f"/api/v1/shipments/{shipment['shipmentId']}", headers=actor).status_code == 200
    update = {key: value for key, value in payload.items() if key not in {"requestKey", "deliveryPin", "collectionMode"}}
    assert client.put(f"/api/v1/shipments/{shipment['shipmentId']}", headers=actor, json=update).status_code == 404
    assert client.post("/api/v1/shipments/cash-on-delivery", headers=actor, json={**payload, "requestKey": str(uuid4())}).status_code == 404
