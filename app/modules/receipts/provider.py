import base64
from dataclasses import dataclass, field
import json
import logging
import re
from io import BytesIO
import zipfile
from xml.etree import ElementTree
import httpx

from app.core.config import get_settings
from app.core.errors import AuthError
from app.modules.clients.schemas import valid_ruc


@dataclass
class ReceiptResult:
    status: str
    code: str
    reference: str | None = None
    files: dict[str, bytes] = field(default_factory=dict)


class LycetBetaProvider:
    def __init__(self, settings, *, transport=None):
        self.settings, self.transport = settings, transport

    def configuration(self, receipt_type: str) -> tuple[dict, str]:
        config = self.settings
        if not config.sunat_beta_enabled or not config.lycet_beta_contract_verified or not config.lycet_api_url or not config.lycet_client_token or not config.sunat_company_json:
            raise AuthError("RECEIPT_PROVIDER_UNAVAILABLE", "El proveedor beta no está configurado; no se emitió un comprobante.", status_code=503)
        try:
            company = json.loads(config.sunat_company_json.get_secret_value())
            series = config.sunat_factura_series if receipt_type == "FACTURA" else config.sunat_boleta_series
            if not valid_ruc(company["ruc"]) or not company["razonSocial"].strip() or not isinstance(company["address"], dict):
                raise ValueError("Invalid issuer")
            if not series or not re.fullmatch(("F" if receipt_type == "FACTURA" else "B") + r"[A-Z0-9]{3}", series):
                raise ValueError("Invalid series")
            return company, series
        except (ValueError, KeyError, TypeError, AttributeError):
            raise AuthError("RECEIPT_PROVIDER_UNAVAILABLE", "Completa el emisor y la serie beta fuera del código.", status_code=503) from None

    async def _request(self, method, endpoint, *, payload=None, params=None):
        # Legacy Lycet authenticates by query token. Never include its URL in application logs.
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        query = {"token": self.settings.lycet_client_token.get_secret_value(), **(params or {})}
        base = str(self.settings.lycet_api_url).rstrip("/")
        if base.endswith("/api/v1"):
            base = base[:-7]
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=7, follow_redirects=False) as client:
                result = await client.request(method, base + endpoint, params=query, json=payload)
            result.raise_for_status()
            return result
        except httpx.HTTPError:
            raise AuthError("RECEIPT_PROVIDER_UNAVAILABLE", "No se verificó el resultado de emisión; consulta el mismo documento antes de reintentar.", status_code=503) from None

    def parse(self, data: dict, *, expected_payload: dict | None = None) -> ReceiptResult:
        try:
            sunat = data.get("sunatResponse", data)
            cdr = sunat["cdrResponse"]
            code = str(cdr["code"])
            if not code.isdigit() or len(code) > 10 or not sunat.get("cdrZip"):
                raise ValueError("Missing authoritative CDR")
            files = {}
            for kind, source in (("cdr", sunat.get("cdrZip")), ("xml", data.get("xml")), ("pdf", data.get("pdf"))):
                if source:
                    if not isinstance(source, str) or len(source) > 14_000_000:
                        raise ValueError("Invalid artifact")
                    content = source.encode() if kind == "xml" and source.lstrip().startswith("<") else base64.b64decode(source, validate=True)
                    if len(content) > 10 * 1024 * 1024 or not content:
                        raise ValueError("Invalid artifact")
                    if kind == "pdf" and not content.startswith(b"%PDF"):
                        raise ValueError("Invalid PDF")
                    if kind == "cdr" and not content.startswith(b"PK"):
                        raise ValueError("Invalid CDR")
                    if kind == "cdr":
                        with zipfile.ZipFile(BytesIO(content)) as archive:
                            members = archive.infolist()
                            if len(members) > 10 or any(item.file_size > 1024 * 1024 or item.flag_bits & 1 for item in members):
                                raise ValueError("Invalid CDR archive")
                            xml_members = [item for item in members if item.filename.lower().endswith(".xml")]
                            if len(xml_members) != 1:
                                raise ValueError("Missing CDR XML")
                            document = archive.read(xml_members[0])
                            if b"\x00" in document or b"<!DOCTYPE" in document.upper() or b"<!ENTITY" in document.upper():
                                raise ValueError("Invalid CDR XML")
                            root = ElementTree.fromstring(document)
                            if root.findtext(".//{*}ResponseCode") != code:
                                raise ValueError("CDR code mismatch")
                            if expected_payload:
                                reference = root.findtext(".//{*}DocumentReference/{*}ID") or ""
                                receiver = root.findtext(".//{*}ReceiverParty/{*}PartyIdentification/{*}ID")
                                series, number = reference.rsplit("-", 1)
                                if series != expected_payload["serie"] or int(number) != int(expected_payload["correlativo"]) or receiver != expected_payload["company"]["ruc"]:
                                    raise ValueError("CDR belongs to another fiscal document or issuer")
                    if kind == "xml" and expected_payload:
                        if b"\x00" in content or b"<!DOCTYPE" in content.upper() or b"<!ENTITY" in content.upper():
                            raise ValueError("Unsafe signed XML")
                        invoice = ElementTree.fromstring(content)
                        reference = invoice.findtext("./{*}ID") or ""
                        supplier = invoice.findtext(".//{*}AccountingSupplierParty/{*}Party/{*}PartyIdentification/{*}ID")
                        series, number = reference.rsplit("-", 1)
                        if series != expected_payload["serie"] or int(number) != int(expected_payload["correlativo"]) or supplier != expected_payload["company"]["ruc"]:
                            raise ValueError("Signed XML does not match the requested fiscal document")
                    files[kind] = content
            status = "ISSUED" if code == "0" and not cdr.get("notes") else "OBSERVED" if code == "0" or int(code) >= 4000 else "REJECTED"
            return ReceiptResult(status, code, files=files)
        except (ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile, ElementTree.ParseError, NotImplementedError, RuntimeError):
            raise AuthError("RECEIPT_PROVIDER_INVALID", "El proveedor no devolvió un CDR verificable; no se marcó como emitido.", status_code=502) from None

    async def emit(self, payload: dict, *, reconcile: bool = False) -> ReceiptResult:
        try:
            if reconcile:
                result = await self._request("GET", "/api/v1/invoice/status", params={
                    "tipo": payload["tipoDoc"], "serie": payload["serie"], "numero": payload["correlativo"],
                    "ruc": payload["company"]["ruc"],
                })
            else:
                result = await self._request("POST", "/api/v1/invoice/send", payload=payload)
            return self.parse(result.json(), expected_payload=payload)
        except ValueError:
            raise AuthError("RECEIPT_PROVIDER_INVALID", "El proveedor no devolvió un documento válido.", status_code=502) from None


def get_receipt_provider():
    return LycetBetaProvider(get_settings())
