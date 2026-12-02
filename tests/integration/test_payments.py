from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import hashlib
import hmac
import json
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings, Settings
from app.core.database import get_session_factory
from app.main import app
from app.modules.payments.models import Payment
from app.modules.payments.provider import MercadoPagoProvider, get_payment_provider
from app.modules.shipments.models import Shipment
from test_shipments import create_internal_payload, preregister, setup_shipments

pytestmark = pytest.mark.local_services


def collection(method="CASH", **changes):
    return {"requestKey": str(uuid4()), "paymentMethod": method, "collected": True, **changes}


def mark_at_destination(shipment_id):
    with get_session_factory()() as session:
        for status, column in (("EN_PREPARACION", "preparation_at"), ("EN_TRANSITO", "in_transit_at"), ("EN_DESTINO", "at_destination_at")):
            session.execute(text(f"UPDATE shipments SET shipment_status=:status, {column}=CURRENT_TIMESTAMP WHERE shipment_id=:id"), {"status": status, "id": shipment_id})
        session.commit()


def test_prepaid_internal_collection_is_atomic_idempotent_and_locked(real_client):
    client, headers, cargo = setup_shipments(real_client)
    payload = create_internal_payload(client, headers, cargo)
    payload.pop("collectionMode")
    payload["payment"] = collection()
    first = client.post("/api/v1/shipments/prepaid", headers=headers, json=payload)
    assert first.status_code == 201
    data = first.json()
    assert data["shipmentStatus"] == "REGISTRADA"
    assert data["priceLocked"] is True
    assert data["collectionMode"] == "ORIGIN"
    assert client.post("/api/v1/shipments/prepaid", headers=headers, json=payload).json()["shipmentId"] == data["shipmentId"]
    payments = client.get(f"/api/v1/shipments/{data['shipmentId']}/payments", headers=headers).json()
    assert len(payments) == 1 and payments[0]["payerClientId"] == data["senderClientId"]
    assert payments[0]["paymentStatus"] == "APPROVED"
    update = {key: value for key, value in payload.items() if key not in {"requestKey", "deliveryPin", "payment"}}
    assert client.put(f"/api/v1/shipments/{data['shipmentId']}", headers=headers, json=update).status_code == 409


def test_cod_only_collects_in_destination_assigns_receiver_and_blocks_second_approval(real_client):
    client, headers, cargo = setup_shipments(real_client)
    payload = create_internal_payload(client, headers, cargo)
    shipment = client.post("/api/v1/shipments/cash-on-delivery", headers=headers, json=payload).json()
    sid = shipment["shipmentId"]
    attempt = collection("YAPE", externalReference="synthetic-operation-" + uuid4().hex[:12])
    assert client.post(f"/api/v1/shipments/{sid}/agency-payment", headers=headers, json=attempt).status_code == 409
    mark_at_destination(sid)
    result = client.post(f"/api/v1/shipments/{sid}/agency-payment", headers=headers, json=attempt)
    assert result.status_code == 201
    assert result.json()["payerClientId"] == shipment["receiverClientId"]
    assert Decimal(result.json()["amount"]) == Decimal(shipment["total"])
    assert client.post(f"/api/v1/shipments/{sid}/agency-payment", headers=headers, json=attempt).json()["paymentId"] == result.json()["paymentId"]
    assert client.post(f"/api/v1/shipments/{sid}/agency-payment", headers=headers, json=collection()).status_code == 409
    with get_session_factory()() as session:
        with pytest.raises(IntegrityError):
            session.execute(text("UPDATE payments SET payer_client_id=:payer WHERE payment_id=:id"), {"payer": shipment["senderClientId"], "id": result.json()["paymentId"]})
            session.commit()
        session.rollback()


def test_origin_preregistration_collected_once_under_concurrency(real_client):
    client, headers, cargo = setup_shipments(real_client)
    _, sid, _ = preregister(client, {**cargo, "collectionMode": "ORIGIN"})

    def collect(_):
        with TestClient(app, base_url="http://localhost") as worker:
            return worker.post(f"/api/v1/shipments/{sid}/agency-payment", headers=headers, json=collection()).status_code
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sorted(pool.map(collect, range(3))) == [201, 409, 409]
    assert client.get(f"/api/v1/shipments/{sid}", headers=headers).json()["shipmentStatus"] == "REGISTRADA"


def online_payload(public):
    return {
        "requestKey": str(uuid4()), "preRegistrationCode": public["preRegistrationCode"],
        "senderDocument": {"documentType": "DNI", "documentNumber": public["senderDocumentNumber"]},
        "paymentMethod": "CARD", "paymentMethodId": "visa", "providerToken": "synthetic-tokenized-card",
        "payerEmail": "synthetic@example.invalid",
    }


def install_provider(monkeypatch, *, status="approved", amount=None, timeout=False):
    state = {}
    def handler(request):
        if request.url.path == "/users/me":
            return httpx.Response(200, json={"id": 123, "tags": ["test_user"]})
        if timeout:
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        if request.method == "POST":
            state.update(json.loads(request.content))
        return httpx.Response(201 if request.method == "POST" else 200, json={
            "id": 12345, "external_reference": state["external_reference"],
            "transaction_amount": amount or state["transaction_amount"], "status": state.get("status_override", status),
            "status_detail": "synthetic_test", "payment_method_id": "visa", "currency_id": "PEN", "live_mode": False,
        })
    config = Settings(_env_file=None, mercadopago_access_token="TEST-synthetic", mercadopago_webhook_secret="synthetic-webhook-secret",
                      mercadopago_sandbox_enabled=True, mercadopago_test_account_id=123)
    provider = MercadoPagoProvider(config, transport=httpx.MockTransport(handler))
    monkeypatch.setitem(app.dependency_overrides, get_payment_provider, lambda: provider)
    monkeypatch.setattr(get_settings(), "mercadopago_webhook_secret", SecretStr("synthetic-webhook-secret"))
    return state


def test_online_verified_approval_and_webhook_retry_are_idempotent(real_client, monkeypatch):
    client, headers, cargo = setup_shipments(real_client)
    original, sid, created = preregister(client, {**cargo, "collectionMode": "ORIGIN"})
    payload = online_payload({**created.json(), "senderDocumentNumber": original["sender"]["documentNumber"]})
    install_provider(monkeypatch)
    first = client.post("/api/v1/public/payments", json=payload)
    assert first.status_code == 200
    assert first.json()["paymentStatus"] == "APPROVED"
    assert first.json()["shipmentCode"].startswith("L")
    assert set(first.json()) == {"requestKey", "paymentStatus", "amount", "currency", "shipmentCode"}
    assert client.post("/api/v1/public/payments", json=payload).json() == first.json()
    timestamp, request_id, reference = str(int(time.time())), "synthetic-request", "12345"
    digest = hmac.new(b"synthetic-webhook-secret", f"id:{reference};request-id:{request_id};ts:{timestamp};".encode(), hashlib.sha256).hexdigest()
    callback_headers = {"X-Signature": f"ts={timestamp},v1={digest}", "X-Request-ID": request_id}
    assert client.post(f"/api/v1/payments/mercadopago/webhook?data.id={reference}", headers=callback_headers, json={"status": "REJECTED"}).status_code == 200
    assert client.post(f"/api/v1/payments/mercadopago/webhook?data.id={reference}", json={"status": "APPROVED"}).status_code == 401
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(Payment)) == 1
        assert session.get(Shipment, sid).price.is_locked is True


@pytest.mark.parametrize("scenario", ["timeout", "mismatch", "rejected", "pending"])
def test_online_uncertainty_and_rejection_never_become_local_success(real_client, monkeypatch, scenario):
    client, headers, cargo = setup_shipments(real_client)
    original, sid, created = preregister(client, {**cargo, "collectionMode": "ORIGIN"})
    payload = online_payload({**created.json(), "senderDocumentNumber": original["sender"]["documentNumber"]})
    install_provider(monkeypatch, status=scenario if scenario in {"pending", "rejected"} else "approved", amount="1.00" if scenario == "mismatch" else None, timeout=scenario == "timeout")
    result = client.post("/api/v1/public/payments", json=payload)
    expected = {"timeout": 503, "mismatch": 502, "rejected": 200, "pending": 200}[scenario]
    assert result.status_code == expected
    with get_session_factory()() as session:
        payment = session.scalar(select(Payment))
        assert payment.payment_status == ("REJECTED" if scenario == "rejected" else "PENDING")
        shipment = session.get(Shipment, sid)
        assert shipment.shipment_status == "PRE_REGISTRADA"
        assert not shipment.price.is_locked
    if scenario != "rejected":
        assert client.post(f"/api/v1/shipments/{sid}/cancel", headers=headers, json={"reasonCode": "ANULADO_SECRETARIA"}).status_code == 409


def test_online_missing_configuration_does_not_create_fake_attempt(real_client):
    client, headers, cargo = setup_shipments(real_client)
    original, sid, created = preregister(client, {**cargo, "collectionMode": "ORIGIN"})
    payload = online_payload({**created.json(), "senderDocumentNumber": original["sender"]["documentNumber"]})
    assert client.post("/api/v1/public/payments", json=payload).status_code == 503
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(Payment)) == 0
