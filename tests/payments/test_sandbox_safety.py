import asyncio
from decimal import Decimal

import httpx
import pytest

from app.core.errors import AuthError
from app.modules.payments.provider import MercadoPagoProvider
from test_payment_provider import online_input, settings


def test_non_test_account_is_blocked_before_any_charge_request():
    calls = []
    def handler(request):
        calls.append(request.method)
        return httpx.Response(200, json={"id": 123, "tags": []})
    with pytest.raises(AuthError) as error:
        asyncio.run(MercadoPagoProvider(settings(), transport=httpx.MockTransport(handler)).create(online_input(), Decimal("43.66")))
    assert error.value.code == "PAYMENT_SANDBOX_ACCOUNT_REQUIRED"
    assert calls == ["GET"]
