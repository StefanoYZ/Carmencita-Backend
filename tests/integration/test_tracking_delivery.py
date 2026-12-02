from datetime import UTC, datetime
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from fastapi.testclient import TestClient
from app.main import app
from app.core.database import get_session_factory
from app.modules.clients.models import Client
from app.modules.shipments.models import Shipment
from app.modules.tracking.models import Delivery
from test_shipments import setup_shipments, create_internal_payload
from test_payments import collection
from test_agencies import identity, role_ids
from test_identity import login

pytestmark = pytest.mark.local_services


def shipment_for_delivery(real_client):
    client, headers, cargo = setup_shipments(real_client)
    payload = create_internal_payload(client, headers, cargo)
    shipment = client.post("/api/v1/shipments/cash-on-delivery", headers=headers, json=payload).json()
    sid = shipment["shipmentId"]
    with get_session_factory()() as session:
        recipient = session.get(Client, payload["receiverClientId"])
        details = dict(shipmentCode=shipment["shipmentCode"], receiverDni=recipient.document_number,
                       fullName=recipient.full_name, phone=recipient.phone, deliveryPin="1234")
    return client, headers, sid, shipment, details


def transit_fixture(sid):
    # Synthetic fixture only: production transitions are owned by load orders.
    with get_session_factory()() as session:
        shipment = session.get(Shipment, sid)
        shipment.shipment_status, shipment.preparation_at = "EN_PREPARACION", datetime.now(UTC)
        session.flush()
        shipment.shipment_status, shipment.in_transit_at = "EN_TRANSITO", datetime.now(UTC)
        session.commit()


def test_tracking_allowlist_label_and_delivery_require_arrival_and_payment(real_client):
    client, headers, sid, shipment, details = shipment_for_delivery(real_client)
    public = client.get(f"/api/v1/public/tracking/{shipment['shipmentCode']}")
    assert public.status_code == 200
    assert set(public.json()) == {"shipmentCode", "origin", "destination", "shipmentStatus", "receiverName"}
    label = client.get(f"/api/v1/shipments/{sid}/label", headers=headers)
    assert label.status_code == 200 and b"<svg" in label.content
    assert details["phone"].encode() not in label.content
    assert client.get(f"/api/v1/shipments/{sid}/label").status_code == 401
    assert client.post(f"/api/v1/shipments/{sid}/arrive", headers=headers).status_code == 409
    transit_fixture(sid)
    assert client.post(f"/api/v1/shipments/{sid}/arrive", headers=headers).json()["shipmentStatus"] == "EN_DESTINO"
    assert client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json=details).status_code == 409
    assert client.post(f"/api/v1/shipments/{sid}/agency-payment", headers=headers, json=collection()).status_code == 201
    assert client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json={**details, "deliveryPin": "9999"}).status_code == 422
    assert client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json={**details, "phone": "000000001"}).status_code == 422
    result = client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json=details)
    assert result.status_code == 200 and result.json()["receiverType"] == "DESTINATARIO"
    assert "deliveryPin" not in result.json()
    assert client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json=details).json()["deliveryId"] == result.json()["deliveryId"]
    assert client.get(f"/api/v1/shipments/{sid}", headers=headers).json()["shipmentStatus"] == "ENTREGADA"
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(Delivery)) == 1
        evidence = session.get(Delivery, result.json()["deliveryId"])
        evidence.receiver_name = "Intento de modificación"
        with pytest.raises(IntegrityError):
            session.commit()


def test_third_party_delivery_does_not_create_master_client_and_concurrent_replay(real_client):
    client, headers, sid, _, details = shipment_for_delivery(real_client)
    transit_fixture(sid)
    client.post(f"/api/v1/shipments/{sid}/arrive", headers=headers)
    assert client.post(f"/api/v1/shipments/{sid}/agency-payment", headers=headers, json=collection()).status_code == 201
    details = {**details, "receiverDni": "00999999", "fullName": "Tercero sintético", "phone": "000000009"}
    def deliver(_):
        with TestClient(app, base_url="http://localhost") as worker:
            result = worker.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json=details)
            assert result.status_code == 200
            return result.json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(deliver, range(2)))
    assert results[0]["deliveryId"] == results[1]["deliveryId"]
    assert results[0]["receiverType"] == "TERCERO_AUTORIZADO"
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(Client)) == 2


def test_delivery_pin_quota_is_shared_for_shipment(real_client):
    client, headers, sid, _, details = shipment_for_delivery(real_client)
    for _ in range(5):
        assert client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json={**details, "deliveryPin": "9999"}).status_code == 422
    limited = client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json=details)
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0


def test_origin_secretary_cannot_receive_or_deliver_at_destination(real_client):
    client, headers, sid, shipment, details = shipment_for_delivery(real_client)
    roles = role_ids(client, headers)
    secretary = identity("origindelivery")
    assert client.post(f"/api/v1/agencies/{shipment['originAgencyId']}/users", headers=headers,
                       json={**secretary, "roleId": roles["SECRETARY"]}).status_code == 201
    for permission in client.get("/api/v1/permissions", headers=headers).json():
        if permission["permissionName"] in {"SHIPMENTS_READ", "DELIVERIES_CREATE"}:
            assert client.put(f"/api/v1/roles/{roles['SECRETARY']}/permissions/{permission['permissionId']}", headers=headers).status_code == 200
    actor = {"Authorization": f"Bearer {login(client, {key: secretary[key] for key in ('username', 'password')})}"}
    assert client.post(f"/api/v1/shipments/{sid}/arrive", headers=actor).status_code == 404
    assert client.post(f"/api/v1/shipments/{sid}/delivery", headers=actor, json=details).status_code == 404


def test_delivery_uses_shipment_phone_snapshot_after_master_contact_changes(real_client):
    client, headers, sid, shipment, details = shipment_for_delivery(real_client)
    original_phone = details["phone"]
    new_phone = "000000008"
    assert original_phone != new_phone
    transit_fixture(sid)
    assert client.post(f"/api/v1/shipments/{sid}/arrive", headers=headers).status_code == 200
    assert client.post(f"/api/v1/shipments/{sid}/agency-payment", headers=headers, json=collection()).status_code == 201
    update = client.patch(f"/api/v1/clients/{shipment['receiverClientId']}", headers=headers, json={
        "fullName": details["fullName"], "phone": new_phone, "email": None,
    })
    assert update.status_code == 200
    wrong = client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json={**details, "phone": new_phone})
    assert wrong.status_code == 422
    delivered = client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json=details)
    assert delivered.status_code == 200
    evidence = delivered.json()
    assert evidence["receiverType"] == "DESTINATARIO" and evidence["receiverPhone"] == original_phone
    # Replaying never rebuilds immutable evidence from the latest directory contact.
    replay = client.post(f"/api/v1/shipments/{sid}/delivery", headers=headers, json=details)
    assert replay.status_code == 200
    repeated = replay.json()
    assert datetime.fromisoformat(repeated.pop("deliveredAt")) == datetime.fromisoformat(evidence["deliveredAt"])
    assert repeated == {key: value for key, value in evidence.items() if key != "deliveredAt"}
    with get_session_factory()() as session:
        assert session.get(Client, shipment["receiverClientId"]).phone == new_phone
        assert session.get(Shipment, sid).receiver_phone == original_phone
        assert session.get(Delivery, evidence["deliveryId"]).receiver_phone == original_phone
