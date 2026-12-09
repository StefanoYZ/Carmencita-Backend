import json
import asyncio
import httpx
from app.core.config import Settings
from app.modules.assistant.provider import GroqProvider,safe_payload,ALLOWED
from app.modules.shipments.schemas import ShipmentDetails


def cargo():
    return ShipmentDetails(originAgencyId=1,destinationAgencyId=2,weightKg="1",lengthCm="10",widthCm="10",heightCm="10",
        fragility="BAJA",contentType="OTROS",baseOrientation="LARGO_ANCHO",
        description="libros PersonaInventada 00000000 +000000000 correo@example.invalid clave 1234")


def test_groq_receives_only_canonical_terms_and_numeric_package_fields():
    payload=safe_payload(cargo())
    assert set(payload)==ALLOWED and payload["semanticTerms"]==["libros"]
    serialized=json.dumps(payload)
    for value in ("PersonaInventada","00000000","example.invalid","1234","originAgencyId"):
        assert value not in serialized
    captured=[]
    def handler(request):
        captured.append(json.loads(request.content))
        return httpx.Response(200,json={"choices":[{"message":{"content":'{"classification":"INCOHERENT"}'}}]})
    provider=GroqProvider(Settings(_env_file=None,groq_enabled=True,groq_api_key="synthetic-token"),transport=httpx.MockTransport(handler))
    assert asyncio.run(provider.classify(cargo()))==("INCOHERENT","GROQ")
    assert "PersonaInventada" not in json.dumps(captured)


def test_groq_timeout_is_inconclusive_not_runtime_mock_success():
    def timeout(request):
        raise httpx.ReadTimeout("synthetic",request=request)
    provider=GroqProvider(Settings(_env_file=None,groq_enabled=True,groq_api_key="synthetic-token"),transport=httpx.MockTransport(timeout))
    assert asyncio.run(provider.classify(cargo()))==("INCONCLUSIVE","UNAVAILABLE")
