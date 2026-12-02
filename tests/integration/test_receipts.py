import base64
import hashlib
import json
from io import BytesIO
import zipfile
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.artifacts import LocalArtifactStore, get_artifact_store, verified_bytes
from app.core.errors import AuthError
from app.core.config import Settings
from app.main import app
from app.modules.clients.schemas import valid_ruc
from app.modules.receipts.models import Receipt, ReceiptFile, ReceiptFileVersion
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


def provider(monkeypatch, tmp_path, *, timeout=False, code="0", include_xml=True, pdf=None):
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
        response = {"sunatResponse": {
            "cdrResponse": {"code": code}, "cdrZip": base64.b64encode(content.getvalue()).decode(),
        }}
        if include_xml:
            response["xml"] = xml
        if pdf is not None:
            response["pdf"] = base64.b64encode(pdf).decode()
        return httpx.Response(200, json=response)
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


def test_reconciliation_replaces_current_cdr_without_resubmitting_document(real_client, monkeypatch, tmp_path):
    client, headers, pid = paid_shipment(real_client)
    provider(monkeypatch, tmp_path, code="4001")
    first_key, second_key = str(uuid4()), str(uuid4())
    first = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers,
        json={"requestKey": first_key, "receiptType": "BOLETA"})
    assert first.status_code == 200 and first.json()["receiptStatus"] == "OBSERVED"
    rid = first.json()["receiptId"]
    before = client.get(f"/api/v1/receipts/{rid}/files/cdr", headers=headers)
    assert before.status_code == 200
    calls = provider(monkeypatch, tmp_path, code="0")
    second = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers,
        json={"requestKey": second_key, "receiptType": "BOLETA"})
    assert second.status_code == 200 and second.json()["receiptStatus"] == "ISSUED"
    assert calls == ["GET"]
    after = client.get(f"/api/v1/receipts/{rid}/files/cdr", headers=headers)
    assert after.status_code == 200
    from xml.etree import ElementTree
    with zipfile.ZipFile(BytesIO(after.content)) as archive:
        root = ElementTree.fromstring(archive.read("cdr.xml"))
    assert root.findtext(".//ResponseCode") == "0"
    assert after.content != before.content
    # A replay does not create another artifact version or send another request.
    replay = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers,
        json={"requestKey": second_key, "receiptType": "BOLETA"})
    assert replay.status_code == 200 and calls == ["GET"]
    store = LocalArtifactStore(tmp_path)
    with get_session_factory()() as session:
        versions = list(session.scalars(select(ReceiptFileVersion).where(ReceiptFileVersion.receipt_id == rid)))
        assert len(versions) == 4
        for key, code, status, expected in ((first_key, "4001", "OBSERVED", before.content), (second_key, "0", "ISSUED", after.content)):
            cdr = next(v for v in versions if v.kind == "cdr" and v.request_key == key)
            assert (cdr.provider_status_code, cdr.result_status) == (code, status)
            assert verified_bytes(store, cdr.object_key, cdr.sha256) == expected
        versions[0].result_status = "REJECTED"
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        session.delete(versions[0])
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_reconciliation_does_not_publish_optional_files_from_previous_response(real_client, monkeypatch, tmp_path):
    client, headers, pid = paid_shipment(real_client)
    provider(monkeypatch, tmp_path, code="4001", pdf=b"%PDF-synthetic-observed")
    first = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers,
        json={"requestKey": str(uuid4()), "receiptType": "BOLETA"})
    assert first.status_code == 200 and first.json()["files"] == ["cdr", "pdf", "xml"]
    rid = first.json()["receiptId"]
    provider(monkeypatch, tmp_path, include_xml=False)
    second = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers,
        json={"requestKey": str(uuid4()), "receiptType": "BOLETA"})
    assert second.status_code == 200 and second.json()["receiptStatus"] == "ISSUED"
    assert second.json()["files"] == ["cdr"]
    for kind in ("pdf", "xml"):
        missing = client.get(f"/api/v1/receipts/{rid}/files/{kind}", headers=headers)
        assert missing.status_code == 404
    with get_session_factory()() as session:
        old_pdf = session.scalar(select(ReceiptFileVersion).where(ReceiptFileVersion.receipt_id == rid, ReceiptFileVersion.kind == "pdf"))
        assert verified_bytes(LocalArtifactStore(tmp_path), old_pdf.object_key, old_pdf.sha256) == b"%PDF-synthetic-observed"


def test_artifact_storage_failure_preserves_previous_current_files_and_history(real_client, monkeypatch, tmp_path):
    client, headers, pid = paid_shipment(real_client)
    provider(monkeypatch, tmp_path, code="4001")
    first = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers,
        json={"requestKey": str(uuid4()), "receiptType": "BOLETA"})
    assert first.status_code == 200
    rid = first.json()["receiptId"]
    before = client.get(f"/api/v1/receipts/{rid}/files/cdr", headers=headers).content
    objects_before = {p.name for p in tmp_path.iterdir()}
    provider(monkeypatch, tmp_path)

    class FailingStore(LocalArtifactStore):
        writes = 0

        def put(self, content, content_type):
            self.writes += 1
            if self.writes == 2:
                raise AuthError("STORAGE_UNAVAILABLE", "Fallo sintético de almacenamiento.", status_code=503)
            return super().put(content, content_type)

    store = FailingStore(tmp_path)
    monkeypatch.setitem(app.dependency_overrides, get_artifact_store, lambda: store)
    failed = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers,
        json={"requestKey": str(uuid4()), "receiptType": "BOLETA"})
    assert failed.status_code == 503
    current = client.get(f"/api/v1/payments/{pid}/receipt", headers=headers).json()
    assert current["receiptStatus"] != "ISSUED"
    assert client.get(f"/api/v1/receipts/{rid}/files/cdr", headers=headers).content == before
    assert {p.name for p in tmp_path.iterdir()} == objects_before
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ReceiptFileVersion)) == 2


@pytest.mark.parametrize("local_identity", [14], indirect=True)
def test_upgrade_preserves_existing_artifacts_without_inventing_result_provenance(real_client, monkeypatch, tmp_path):
    from scripts.apply_schema import apply_schema
    from scripts.local_services import ROOT
    client, headers, pid = paid_shipment(real_client)
    disabled = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers,
        json={"requestKey": str(uuid4()), "receiptType": "BOLETA"})
    assert disabled.status_code == 503
    rid = client.get(f"/api/v1/payments/{pid}/receipt", headers=headers).json()["receiptId"]
    store = LocalArtifactStore(tmp_path)
    content = b"<synthetic-pre-upgrade-artifact/>"
    key, digest = store.put(content, "application/xml"), hashlib.sha256(content).hexdigest()
    with get_session_factory()() as session:
        session.add(ReceiptFile(receipt_id=rid, kind="xml", object_key=key, content_type="application/xml", sha256=digest))
        session.commit()
    apply_schema(ROOT / "sql")
    apply_schema(ROOT / "sql")
    with get_session_factory()() as session:
        versions = list(session.scalars(select(ReceiptFileVersion)))
        assert len(versions) == 1
        version = versions[0]
        assert version.result_status == "LEGACY_UNVERIFIED"
        assert version.request_key is None and version.provider_status_code is None
        assert verified_bytes(store, version.object_key, version.sha256) == content
        assert session.get(ReceiptFile, (rid, "xml")).object_key == key
