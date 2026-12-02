from io import BytesIO
import json
import os
from pathlib import Path
import secrets
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core import recovery
from app.core.artifacts import LocalArtifactStore
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.modules.clients.models import Client
from app.modules.payments.models import Payment
from app.modules.shipments.models import Shipment
from test_claims import png
from test_receipts import paid_shipment, provider
from scripts.local_services import APP_USER, OWNER, PG_PORT

pytestmark = pytest.mark.local_services


@pytest.fixture
def recovery_target(local_identity):
    credentials = json.loads((Path(os.environ["LOCALAPPDATA"]) / "Carmencita/local-development/development-credentials.json").read_text())
    name = "carmencita_recovery_" + secrets.token_hex(8)
    options = dict(host="127.0.0.1", port=PG_PORT, dbname="postgres", user=OWNER,
                   password=credentials["owner_password"], autocommit=True, connect_timeout=5)
    with psycopg.connect(**options) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(name), sql.Identifier(APP_USER)))
    try:
        yield recovery.local_url(get_settings().database_url).set(database=name)
    finally:
        with psycopg.connect(**options) as connection:
            connection.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def bundle_fixture(real_client, monkeypatch, tmp_path):
    monkeypatch.setattr(recovery, "recovery_root", lambda: tmp_path / "private-recovery")
    source_objects = tmp_path / "source-objects"
    client, headers, pid = paid_shipment(real_client)
    provider(monkeypatch, source_objects)
    result = client.post(f"/api/v1/payments/{pid}/receipt", headers=headers,
                         json={"requestKey": str(uuid4()), "receiptType": "BOLETA"})
    assert result.status_code == 200
    with get_session_factory()() as session:
        payment = session.get(Payment, pid)
        shipment = session.get(Shipment, payment.shipment_id)
        sender = session.get(Client, shipment.sender_client_id)
        body = dict(requestKey=str(uuid4()), shipmentCode=shipment.shipment_code, claimantRole="SENDER",
                    claimantDocument={"documentType": sender.document_type, "documentNumber": sender.document_number},
                    categoryCode="SERVICIO", description="Reclamo sintético para prueba de recuperación.",
                    privacyAccepted=True, privacyNoticeVersion="2026-12-02")
        amount, sid = payment.amount, shipment.shipment_id
    created = client.post("/api/v1/public/claims", json=body)
    assert created.status_code == 201
    claim = created.json()
    uploaded = client.post(f"/api/v1/public/claims/{claim['caseCode']}/attachments?extension=png",
                           headers={"Content-Type": "image/png", "X-Claim-Capability": claim["uploadToken"]}, content=png())
    assert uploaded.status_code == 201
    bundle = recovery.recovery_root() / "bundle"
    with get_session_factory()() as session:
        manifest = recovery.backup_bundle(session, LocalArtifactStore(source_objects), bundle)
    return bundle, manifest, amount, pid, sid


def test_native_backup_restore_verifies_all_tables_money_sequences_and_private_objects(real_client,recovery_target,monkeypatch,tmp_path):
    client, _ = real_client
    probe = client.get("/ready")
    assert probe.status_code == 200 and probe.json()["components"] == {"database": "up", "redis": "up"}
    bundle, manifest, amount, pid, sid = bundle_fixture(real_client,monkeypatch,tmp_path)
    store = LocalArtifactStore(recovery.recovery_root() / "restored-objects")
    report = recovery.restore_bundle(bundle, recovery_target, store)
    assert report["status"] == "VERIFIED_LOCAL_RESTORE" and report["productionSlaCertified"] is False
    assert report["verifiedObjects"] == 3 and report["schemaVersion"] == manifest.schema_version
    assert report["restoreAndVerificationSeconds"] > 0
    report_path = recovery.record_report(report)
    assert json.loads(report_path.read_text()) == report
    print(json.dumps(report))
    engine = create_engine(recovery_target)
    try:
        with Session(engine) as session:
            assert session.get(Payment, pid).amount == amount
            assert session.get(Shipment, sid).shipment_status == "REGISTRADA"
            assert session.scalar(text("SELECT nextval(pg_get_serial_sequence('shipments','shipment_id'))")) > sid
    finally:
        engine.dispose()
    # Never overwrite even the same successfully recovered target.
    with pytest.raises(ValueError):
        recovery.restore_bundle(bundle, recovery_target, LocalArtifactStore(recovery.recovery_root() / "second-objects"))


@pytest.mark.parametrize("damaged", ["dump", "object"])
def test_corrupt_bundles_are_rejected_before_modifying_recovery_target(real_client,recovery_target,monkeypatch,tmp_path,damaged):
    bundle, manifest, _, _, _ = bundle_fixture(real_client,monkeypatch,tmp_path)
    path = bundle / "database.dump" if damaged == "dump" else bundle / "objects" / next(iter(manifest.artifacts))
    path.write_bytes(b"synthetic-corruption")
    with pytest.raises(ValueError):
        recovery.restore_bundle(bundle,recovery_target,LocalArtifactStore(recovery.recovery_root() / "never-created"))
    engine = create_engine(recovery_target)
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")) == 0
    finally:
        engine.dispose()
