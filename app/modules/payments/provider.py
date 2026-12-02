from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import re
import time
from uuid import UUID

import httpx

from app.core.config import Settings, get_settings
from app.core.errors import AuthError
from app.modules.payments.schemas import OnlinePaymentInput


@dataclass(frozen=True)
class ProviderResult:
    external_reference: str
    merchant_reference: str
    amount: Decimal
    status: str
    method: str
    result_code: str


class MercadoPagoProvider:
    """Payments API retained from the legacy contract; no test-name approval fallback."""
    def __init__(self, settings: Settings, *, transport=None):
        self.settings, self.transport = settings, transport

    def require_configured(self):
        token = self.settings.mercadopago_access_token
        if not self.settings.mercadopago_sandbox_enabled or not token or not self.settings.mercadopago_webhook_secret or self.settings.mercadopago_test_account_id is None:
            raise AuthError("PAYMENT_PROVIDER_UNAVAILABLE", "El proveedor online no está configurado; no se realizó ningún cobro.", status_code=503)

    async def verify_test_account(self) -> None:
        self.require_configured()
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=5, follow_redirects=False) as client:
                response = await client.get("https://api.mercadopago.com/users/me", headers={
                    "Authorization": f"Bearer {self.settings.mercadopago_access_token.get_secret_value()}",
                })
            response.raise_for_status()
            account = response.json()
            if account.get("id") != self.settings.mercadopago_test_account_id or "test_user" not in account.get("tags", []):
                raise ValueError("Not a verified test account")
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            raise AuthError("PAYMENT_SANDBOX_ACCOUNT_REQUIRED", "No se pudo verificar la cuenta de pruebas. No se inició un cobro.", status_code=503) from None

    def _parse(self, data: dict) -> ProviderResult:
        try:
            status = {
                "approved": "APPROVED", "rejected": "REJECTED", "cancelled": "REJECTED",
                "pending": "PENDING", "in_process": "PENDING", "authorized": "PENDING",
            }[data["status"]]
            reference = str(data["id"])
            amount = Decimal(str(data["transaction_amount"]))
            if not re.fullmatch(r"[0-9]{1,50}", reference) or data.get("currency_id") != "PEN" or data.get("live_mode") is not False:
                raise ValueError("Invalid payment response")
            if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
                raise ValueError("Invalid payment amount")
            method = str(data["payment_method_id"])
            detail = str(data.get("status_detail", "provider_response"))
            if not re.fullmatch(r"[a-z0-9_]{1,50}", detail):
                detail = "provider_response"
            return ProviderResult(reference, str(data["external_reference"]), amount, status, method, detail)
        except (ValueError, TypeError, KeyError, InvalidOperation):
            raise AuthError("PAYMENT_PROVIDER_INVALID_RESPONSE", "El proveedor devolvió un resultado no verificable. No se aprobó localmente.", status_code=502) from None

    async def _request(self, method: str, path: str, *, body=None, request_key: str | None = None) -> ProviderResult:
        self.require_configured()
        headers = {"Authorization": f"Bearer {self.settings.mercadopago_access_token.get_secret_value()}"}
        if request_key:
            headers["X-Idempotency-Key"] = request_key
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=7, follow_redirects=False) as client:
                response = await client.request(method, f"https://api.mercadopago.com/v1/payments{path}", headers=headers, json=body)
            response.raise_for_status()
            return self._parse(response.json())
        except (httpx.HTTPError, ValueError, TypeError):
            # A transport error is not a rejected charge: preserve PENDING until reconciliation.
            raise AuthError("PAYMENT_PROVIDER_UNAVAILABLE", "No se pudo verificar el resultado del proveedor. El intento queda pendiente de conciliación.", status_code=503) from None

    async def create(self, payload: OnlinePaymentInput, amount: Decimal) -> ProviderResult:
        await self.verify_test_account()
        body = {
            "transaction_amount": float(amount), "token": payload.provider_token.get_secret_value(),
            "description": "Servicio de transporte", "installments": 1,
            "payment_method_id": payload.payment_method_id, "external_reference": str(payload.request_key),
            "payer": {"email": payload.payer_email, "identification": {
                "type": payload.sender_document.document_type, "number": payload.sender_document.document_number,
            }},
        }
        if self.settings.mercadopago_notification_url:
            body["notification_url"] = str(self.settings.mercadopago_notification_url)
        return await self._request("POST", "", body=body, request_key=str(payload.request_key))

    async def retrieve(self, reference: str) -> ProviderResult:
        if not re.fullmatch(r"[0-9]{1,50}", reference):
            raise AuthError("VALIDATION_ERROR", "Referencia de proveedor no válida.", status_code=422)
        return await self._request("GET", f"/{reference}")

    async def find_by_request(self, request_key: str) -> ProviderResult:
        self.require_configured()
        key = str(UUID(request_key))
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=7, follow_redirects=False) as client:
                response = await client.get("https://api.mercadopago.com/v1/payments/search", params={
                    "external_reference": key,
                }, headers={"Authorization": f"Bearer {self.settings.mercadopago_access_token.get_secret_value()}"})
            response.raise_for_status()
            results = response.json()["results"]
            if not isinstance(results, list) or len(results) != 1:
                raise ValueError("Missing or ambiguous payment")
            return self._parse(results[0])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise AuthError("PAYMENT_RECONCILIATION_PENDING", "El proveedor todavía no permite conciliar un resultado único. El intento permanece pendiente.", status_code=503) from None


def verify_webhook_signature(signature: str, request_id: str, payment_id: str, settings: Settings) -> None:
    secret = settings.mercadopago_webhook_secret
    if secret is None:
        raise AuthError("PAYMENT_PROVIDER_UNAVAILABLE", "El webhook no está configurado.", status_code=503)
    try:
        parts = [part.strip().split("=", 1) for part in signature.split(",")]
        values = dict(parts)
        if len(parts) != 2 or set(values) != {"ts", "v1"}:
            raise ValueError("Invalid signature")
        timestamp = values["ts"]
        seconds = int(timestamp) / (1000 if len(timestamp) == 13 else 1)
        if not re.fullmatch(r"[0-9]{10}|[0-9]{13}", timestamp) or abs(time.time() - seconds) > settings.payment_webhook_tolerance_seconds:
            raise ValueError("Expired signature")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", request_id) or not re.fullmatch(r"[0-9]{1,50}", payment_id):
            raise ValueError("Invalid notification")
        manifest = f"id:{payment_id};request-id:{request_id};ts:{timestamp};"
        expected = hmac.new(secret.get_secret_value().encode(), manifest.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, values["v1"]):
            raise ValueError("Invalid signature")
    except (ValueError, TypeError):
        raise AuthError("PAYMENT_WEBHOOK_INVALID", "La notificación no tiene una firma vigente válida.", status_code=401) from None


def get_payment_provider() -> MercadoPagoProvider:
    return MercadoPagoProvider(get_settings())
