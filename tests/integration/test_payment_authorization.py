from uuid import uuid4

from sqlalchemy import select
import pytest

from app.core.database import get_session_factory
from app.main import app
from app.modules.payments.models import Payment
from test_payments import install_provider, online_payload
from test_shipments import preregister, setup_shipments

pytestmark = pytest.mark.local_services


def test_public_payment_context_never_exposes_another_persons_data(real_client, monkeypatch):
    client, headers, cargo = setup_shipments(real_client)
    original, sid, created = preregister(client, {**cargo, "collectionMode": "ORIGIN"})
    lookup = {
        "preRegistrationCode": created.json()["preRegistrationCode"],
        "senderDocument": {"documentType": "DNI", "documentNumber": original["sender"]["documentNumber"]},
    }
    context = client.post("/api/v1/public/payment-context", json=lookup)
    assert context.status_code == 200
    assert set(context.json()) == {"amount", "currency", "canPay", "pendingRequestKey"}
    assert context.json()["canPay"] is True
    wrong = {**lookup, "senderDocument": {"documentType": "DNI", "documentNumber": "99999999"}}
    assert client.post("/api/v1/public/payment-context", json=wrong).status_code == 404
    options = client.get("/api/v1/public/payment-options")
    assert options.json() == {"enabled": False, "publicKey": None, "mode": "SANDBOX"}
    payload = online_payload({**created.json(), "senderDocumentNumber": original["sender"]["documentNumber"]})
    provider = install_provider(monkeypatch, status="pending")
    assert client.post("/api/v1/public/payments", json=payload).json()["paymentStatus"] == "PENDING"
    assert client.post("/api/v1/public/payment-context", json=lookup).json()["pendingRequestKey"] == payload["requestKey"]
    provider["status_override"] = "approved"
    refreshed = client.post("/api/v1/public/payment-status", json={**lookup, "requestKey": payload["requestKey"]})
    assert refreshed.status_code == 200
    assert refreshed.json()["paymentStatus"] == "APPROVED"
    assert client.post("/api/v1/public/payment-status", json={**wrong, "requestKey": payload["requestKey"]}).status_code == 404
    with get_session_factory()() as session:
        payment = session.scalar(select(Payment))
        assert "synthetic-tokenized-card" not in payment.request_fingerprint


def test_duplicate_external_reference_rolls_back_entire_new_prepaid_intake(real_client):
    from test_payments import collection
    from test_shipments import create_internal_payload
    from app.modules.shipments.models import Shipment
    from sqlalchemy import func

    client, headers, cargo = setup_shipments(real_client)
    payload = create_internal_payload(client, headers, cargo)
    payload.pop("collectionMode")
    reference = "synthetic-" + uuid4().hex
    payload["payment"] = collection("CARD", externalReference=reference)
    assert client.post("/api/v1/shipments/prepaid", headers=headers, json=payload).status_code == 201
    duplicate = {**payload, "requestKey": str(uuid4()), "payment": collection("CARD", externalReference=reference)}
    assert client.post("/api/v1/shipments/prepaid", headers=headers, json=duplicate).status_code == 409
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(Shipment)) == 1
        assert session.scalar(select(func.count()).select_from(Payment)) == 1


def test_uncertain_charge_reconciles_by_merchant_key_without_charging_again(real_client, monkeypatch):
    import json
    import httpx
    from app.core.config import Settings
    from app.modules.payments.provider import MercadoPagoProvider, get_payment_provider

    client, headers, cargo = setup_shipments(real_client)
    original, sid, created = preregister(client, {**cargo, "collectionMode": "ORIGIN"})
    payload = online_payload({**created.json(), "senderDocumentNumber": original["sender"]["documentNumber"]})
    calls = []
    state = {}
    def handler(request):
        calls.append((request.method, request.url.path))
        if request.url.path == "/users/me":
            return httpx.Response(200, json={"id": 123, "tags": ["test_user"]})
        if request.method == "POST":
            state.update(json.loads(request.content))
            raise httpx.ReadTimeout("synthetic unknown result", request=request)
        return httpx.Response(200, json={"results": [{
            "id": 98765, "external_reference": state["external_reference"], "transaction_amount": state["transaction_amount"],
            "currency_id": "PEN", "payment_method_id": "visa", "status": "approved", "live_mode": False,
        }]})
    provider = MercadoPagoProvider(Settings(
        _env_file=None, mercadopago_sandbox_enabled=True, mercadopago_test_account_id=123,
        mercadopago_access_token="TEST-synthetic", mercadopago_webhook_secret="synthetic",
    ), transport=httpx.MockTransport(handler))
    monkeypatch.setitem(app.dependency_overrides, get_payment_provider, lambda: provider)
    assert client.post("/api/v1/public/payments", json=payload).status_code == 503
    payment = client.get(f"/api/v1/shipments/{sid}/payments", headers=headers).json()[0]
    assert payment["paymentStatus"] == "PENDING" and payment["externalReference"] is None
    reconciled = client.post(f"/api/v1/payments/{payment['paymentId']}/reconcile", headers=headers)
    assert reconciled.status_code == 200
    assert reconciled.json()["paymentStatus"] == "APPROVED"
    assert sum(method == "POST" for method, path in calls) == 1
