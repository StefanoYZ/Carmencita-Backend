import httpx

from app.core.config import Settings, get_settings
from app.core.errors import AuthError
from app.modules.clients.schemas import IdentityResponse


class ReniecProvider:
    def __init__(self, settings: Settings, *, transport=None):
        self.settings = settings
        self.transport = transport

    async def lookup(self, dni: str) -> IdentityResponse:
        url, token = self.settings.reniec_api_url, self.settings.reniec_api_token
        if not url or not token:
            raise AuthError("IDENTITY_PROVIDER_UNAVAILABLE", "RENIEC no está configurado. Puedes ingresar los datos manualmente.", status_code=503)
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=5, follow_redirects=False) as client:
                response = await client.post(str(url), json={"dni": dni}, headers={
                    "Authorization": f"Bearer {token.get_secret_value()}", "Accept": "application/json",
                })
            if response.status_code == 404:
                raise AuthError("IDENTITY_NOT_FOUND", "No se encontraron datos de identidad. Puedes ingresarlos manualmente.", status_code=404)
            response.raise_for_status()
            body = response.json()
            data = body.get("data")
            if body.get("success") is not True or not isinstance(data, dict):
                raise ValueError("Invalid identity response")
            # Preserve the legacy provider contract, but return only the two required fields.
            number = str(data.get("dni", data.get("numero", "")))
            name = " ".join(str(data.get(field) or "").strip() for field in ("nombres", "apellido_paterno", "apellido_materno")).strip()
            if number != dni or not name or len(name) > 100:
                raise ValueError("Invalid identity response")
            return IdentityResponse(document_number=dni, full_name=" ".join(name.split()))
        except AuthError:
            raise
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            raise AuthError("IDENTITY_PROVIDER_UNAVAILABLE", "RENIEC no respondió correctamente. Puedes ingresar los datos manualmente.", status_code=503) from None


def get_identity_provider() -> ReniecProvider:
    return ReniecProvider(get_settings())
