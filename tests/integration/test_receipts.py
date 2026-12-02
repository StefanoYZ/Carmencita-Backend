import base64
import json
from io import BytesIO
import zipfile
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select

from app.core.artifacts import LocalArtifactStore, get_artifact_store
from app.core.config import Settings
from app.main import app
from app.modules.clients.schemas import valid_ruc
from app.modules.receipts.models import Receipt
from app.modules.receipts.provider import LycetBetaProvider, get_receipt_provider
from app.core.database import get_session_factory
from test_payments import collection
from test_shipments import create_internal_payload, setup_shipments

pytestmark = pytest.mark.local_services


def paid_shipment(real_client):
    client, headers, cargo = setup_shipments(real_client)
    payload = create_internal_payload(client, headers, cargo)
    payload.pop("collectionMode")
    payload["payment"] = collection()
    shipment = client.post("/api/v1/shipments/prepaid", headers=headers, json=payload).json()
    payment = client.get(f"/api/v1/shipments/{shipment['shipmentId']}/payments", headers=headers).json()[0]
    return client, headers, payment["paymentId"]


def provider(monkeypatch, tmp_path, *, timeout=False, code="0"):
    ruc = next("2000000000" + str(i) for i in range(10) if valid_ruc("2000000000" + str(i)))
    config = Settings(_env_file=None, sunat_beta_enabled=True, lycet_beta_contract_verified=True, lycet_api_url="https://lycet.example.invalid",
                      lycet_client_token="synthetic-token", sunat_company_json='{"ruc":"' + ruc + '","razonSocial":"Emisor sintético","address":{}}',
                      sunat_boleta_series="B001", sunat_factura_series="F001")
    calls = []
    def handler(request):
        calls.append(request.method)
        if timeout:
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        document = json.loads(request.content) if request.method == "POST" else None
        series = document["serie"] if document else request.url.params["serie"]
        number = document["correlativo"] if document else request.url.params["numero"]
        issuer = document["company"]["ruc"] if document else request.url.params["ruc"]
        reference = f"{series}-{number}"
        content = BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            archive.writestr("cdr.xml", f"<ApplicationResponse><ReceiverParty><PartyIdentification><ID>{issuer}</ID></PartyIdentification></ReceiverParty>"
                f"<DocumentResponse><Response><ResponseCode>{code}</ResponseCode></Response><DocumentReference><ID>{reference}</ID></DocumentReference></DocumentResponse></ApplicationResponse>")
        xml = f"<Invoice><ID>{reference}</ID><AccountingSupplierParty><Party><PartyIdentification><ID>{issuer}</ID></PartyIdentification></Party></AccountingSupplierParty></Invoice>"
        return httpx.Response(200, json={"xml": xml, "sunatResponse": {
            "cdrResponse": {"code": code}, "cdrZip": base64.b64encode(content.getvalue()).decode(),
        }})
    monkeypatch.setitem(app.dependency_overrides, get_receipt_provider, lambda: LycetBetaProvider(config, transport=httpx.MockTransport(handler)))
    monkeypatch.setitem(app.dependency_overrides, get_artifact_store, lambda: LocalArtifactStore(tmp_path))
    return calls


def test_receipt_without_configuration_never_looks_issued(real_client):
    client, headers, pid = paid_shipment(real_client)
    payload = {"requestKey": str(uuid4()), "receiptType": "BOLETA"}
    assert client.post(f"/api/v1/payments/{pid}/receipt", headers=headers, json=payload).status_code == 503
    receipt = client.get(f"/api/v1/payments/{pid}/receipt", headers=headers).json()
    assert receipt["receiptStatus"] == "OBSERVED"
    assert receipt["issuedAt"] is None and receipt["files"] == []
    assert client.post(f"/api/v1/payments/{pid}/receipt", headers=headers, json=payload).status_code == 503
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(Receipt)) == 1


def test_receipt_provider_success_is_idempotent_and_downloads_are_private(real_client, monkeypatch, tmp_path):
    client, headers, pid = paid_shipment(real_client)
    calls = provider(monkeypatch, tmp_path)
    payload = {"requestKey": str(uuid4()), "receiptType": "BOLETA"}
    first = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers, json=payload)
    assert first.status_code == 200
    receipt = first.json()
    assert receipt["receiptStatus"] == "ISSUED" and receipt["environment"] == "BETA"
    assert client.post(f"/api/v1/payments/{pid}/receipt", headers=headers, json=payload).json() == receipt
    assert calls == ["POST"]
    file = client.get(f"/api/v1/receipts/{receipt['receiptId']}/files/xml", headers=headers)
    assert file.status_code == 200 and b"<ID>B001-1</ID>" in file.content
    assert file.headers["cache-control"] == "private, no-store"
    assert client.get(f"/api/v1/receipts/{receipt['receiptId']}/files/xml").status_code == 401
    assert "objectKey" not in receipt and "providerPayload" not in receipt


def test_invoice_rejects_non_ruc_and_timeout_remains_pending(real_client, monkeypatch, tmp_path):
    client, headers, pid = paid_shipment(real_client)
    assert client.post(f"/api/v1/payments/{pid}/receipt", headers=headers, json={"requestKey": str(uuid4()), "receiptType": "FACTURA"}).status_code == 422
    calls = provider(monkeypatch, tmp_path, timeout=True)
    assert client.post(f"/api/v1/payments/{pid}/receipt", headers=headers, json={"requestKey": str(uuid4()), "receiptType": "BOLETA"}).status_code == 503
    receipt = client.get(f"/api/v1/payments/{pid}/receipt", headers=headers).json()
    assert receipt["receiptStatus"] == "PENDING" and receipt["issuedAt"] is None
    assert client.post(f"/api/v1/payments/{pid}/receipt", headers=headers, json={"requestKey": str(uuid4()), "receiptType": "BOLETA"}).status_code == 503
    assert calls == ["POST", "GET"]
