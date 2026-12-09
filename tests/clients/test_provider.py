import asyncio

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AuthError
from app.modules.clients.provider import ReniecProvider


def lookup(handler, **configuration):
    provider = ReniecProvider(Settings(
        _env_file=None, reniec_api_url="https://identity.example.invalid/lookup",
        reniec_api_token="synthetic-test-token", **configuration,
    ), transport=httpx.MockTransport(handler))
    return asyncio.run(provider.lookup("00000001"))


def test_provider_minimizes_both_payload_and_result():
    def handler(request):
        assert request.content == b'{"dni":"00000001"}'
        assert request.headers["authorization"] == "Bearer synthetic-test-token"
        return httpx.Response(200, json={"success": True, "data": {
            "numero": "00000001", "nombres": "Persona", "apellido_paterno": "Sintética",
            "apellido_materno": "Prueba", "address": "must not escape provider",
        }})
    result = lookup(handler)
    assert result.model_dump() == {"document_number": "00000001", "full_name": "Persona Sintética Prueba"}


@pytest.mark.parametrize("response", [
    httpx.Response(500, text="private-provider-details"),
    httpx.Response(200, text="invalid-json"),
    httpx.Response(200, json={"success": True, "data": {"numero": "00000002", "nombres": "Wrong"}}),
    httpx.Response(200, json={"success": False}),
    httpx.Response(302, headers={"Location": "https://untrusted.example.invalid"}),
])
def test_provider_failure_never_exposes_remote_data(response):
    with pytest.raises(AuthError) as error:
        lookup(lambda request: response)
    assert error.value.status_code == 503
    assert "manualmente" in error.value.message
    assert "private-provider-details" not in error.value.message


def test_timeout_and_missing_configuration_allow_manual_fallback():
    def timeout(request):
        raise httpx.ReadTimeout("private details", request=request)
    with pytest.raises(AuthError) as error:
        lookup(timeout)
    assert error.value.status_code == 503
    with pytest.raises(AuthError):
        asyncio.run(ReniecProvider(Settings(_env_file=None)).lookup("00000001"))
