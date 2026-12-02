import asyncio
from decimal import Decimal
import hashlib
import hmac
import json
import time
from uuid import uuid4

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AuthError
from app.modules.payments.provider import MercadoPagoProvider, verify_webhook_signature
from app.modules.payments.schemas import AgencyCollection, OnlinePaymentInput


def online_input():
    return OnlinePaymentInput(
        requestKey=str(uuid4()), preRegistrationCode="P00000000000001",
        senderDocument={"documentType": "DNI", "documentNumber": "00000001"},
        paymentMethod="CARD", providerToken="synthetic-tokenized-card", paymentMethodId="visa", payerEmail="synthetic@example.invalid",
    )


def settings():
    return Settings(_env_file=None, mercadopago_access_token="TEST-synthetic", mercadopago_webhook_secret="synthetic-secret",
                    mercadopago_sandbox_enabled=True, mercadopago_test_account_id=123)


def test_provider_uses_server_amount_stable_idempotency_and_minimal_payer():
    payload = online_input()
    def handler(request):
        if request.url.path == "/users/me":
            return httpx.Response(200, json={"id": 123, "tags": ["test_user"]})
        data = json.loads(request.content)
        assert data["transaction_amount"] == 43.66
        assert data["external_reference"] == str(payload.request_key)
        assert request.headers["X-Idempotency-Key"] == str(payload.request_key)
        assert set(data["payer"]) == {"email", "identification"}
        assert "card_number" not in data and "cvv" not in data
        return httpx.Response(201, json={
            "id": 123, "external_reference": data["external_reference"], "transaction_amount": data["transaction_amount"],
            "currency_id": "PEN", "status": "approved", "payment_method_id": "visa", "live_mode": False,
        })
    result = asyncio.run(MercadoPagoProvider(settings(), transport=httpx.MockTransport(handler)).create(payload, Decimal("43.66")))
    assert result.status == "APPROVED"
    assert result.amount == Decimal("43.66")


def test_missing_or_live_credentials_cannot_simulate_an_approval():
    for configuration in (
        Settings(_env_file=None),
        Settings(_env_file=None, mercadopago_access_token="APP_USR-not-authorized", mercadopago_webhook_secret="synthetic"),
    ):
        with pytest.raises(AuthError) as error:
            MercadoPagoProvider(configuration).require_configured()
        assert error.value.status_code == 503


def test_transport_timeout_is_unknown_not_rejected_and_never_contains_token():
    def handler(request):
        if request.url.path == "/users/me":
            return httpx.Response(200, json={"id": 123, "tags": ["test_user"]})
        raise httpx.ReadTimeout("unsafe details", request=request)
    with pytest.raises(AuthError) as error:
        asyncio.run(MercadoPagoProvider(settings(), transport=httpx.MockTransport(handler)).create(online_input(), Decimal("43.66")))
    assert "pendiente" in error.value.message
    assert "unsafe details" not in error.value.message


@pytest.mark.parametrize("changes", [
    {"currency_id": "USD"}, {"live_mode": True}, {"transaction_amount": "NaN"}, {"transaction_amount": "0"},
    {"status": "unverified"}, {"id": "../path"},
])
def test_provider_rejects_unverifiable_results(changes):
    data = {
        "id": 123, "external_reference": str(uuid4()), "transaction_amount": "43.66",
        "currency_id": "PEN", "status": "approved", "payment_method_id": "visa", "live_mode": False, **changes,
    }
    with pytest.raises(AuthError):
        MercadoPagoProvider(settings())._parse(data)


def test_signature_authentication_rejects_tampering_and_stale_replay():
    config = settings()
    timestamp = str(int(time.time()))
    request_id, payment_id = "synthetic-request", "123"
    manifest = f"id:{payment_id};request-id:{request_id};ts:{timestamp};"
    digest = hmac.new(b"synthetic-secret", manifest.encode(), hashlib.sha256).hexdigest()
    signature = f"ts={timestamp},v1={digest}"
    verify_webhook_signature(signature, request_id, payment_id, config)
    with pytest.raises(AuthError):
        verify_webhook_signature(signature, request_id, "124", config)
    with pytest.raises(AuthError):
        verify_webhook_signature("ts=1704908010,v1=" + digest, request_id, payment_id, config)


def test_agency_collection_does_not_accept_amount_payer_or_raw_card_fields():
    from pydantic import ValidationError
    for extra in ({"amount": "1"}, {"payerClientId": 99}, {"cardNumber": "not-accepted"}):
        with pytest.raises(ValidationError):
            AgencyCollection(requestKey=str(uuid4()), paymentMethod="CASH", collected=True, **extra)
    with pytest.raises(ValidationError):
        AgencyCollection(requestKey=str(uuid4()), paymentMethod="YAPE", collected=True)
