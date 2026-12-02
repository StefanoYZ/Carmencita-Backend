from datetime import UTC,datetime,timedelta
from io import BytesIO
from uuid import uuid4
import pytest
from PIL import Image
from sqlalchemy import select,func
from app.core.artifacts import LocalArtifactStore,get_artifact_store
from app.core.database import get_session_factory
from app.main import app
from app.modules.claims.models import Claim,ClaimEvent
from test_shipments import setup_shipments,create_internal_payload
from test_agencies import identity,role_ids
from test_identity import login

pytestmark=pytest.mark.local_services


def setup_claim(real_client,monkeypatch,tmp_path):
    client,headers,cargo=setup_shipments(real_client)
    payload=create_internal_payload(client,headers,cargo)
    shipment=client.post("/api/v1/shipments/cash-on-delivery",headers=headers,json=payload).json()
    with get_session_factory()() as session:
        from app.modules.clients.models import Client
        sender=session.get(Client,payload["senderClientId"])
        document=dict(documentType=sender.document_type,documentNumber=sender.document_number)
    roles=role_ids(client,headers)
    secretary=identity("claimsecretary")
    assert client.post(f"/api/v1/agencies/{cargo['originAgencyId']}/users",headers=headers,json={**secretary,"roleId":roles["SECRETARY"]}).status_code==201
    for p in client.get("/api/v1/permissions",headers=headers).json():
        if p["permissionName"] in {"CLAIMS_READ","CLAIMS_MANAGE","CLAIMS_VERIFY"}:
            role=roles["AGENCY_ADMIN"] if p["permissionName"]=="CLAIMS_VERIFY" else roles["SECRETARY"]
            assert client.put(f"/api/v1/roles/{role}/permissions/{p['permissionId']}",headers=headers).status_code==200
    staff={"Authorization":f"Bearer {login(client,{k:secretary[k] for k in ('username','password')})}"}
    # setup_route creates a real synthetic agency admin with a known test-only identity.
    users=client.get(f"/api/v1/agencies/{cargo['originAgencyId']}/users",headers=headers).json()
    agency_admin=next(u for u in users if "AGENCY_ADMIN" in u["roles"])
    # The actual password is the shared synthetic fixture constant, not production data.
    admin_password="SyntheticLocalPassword123"
    manager={"Authorization":f"Bearer {login(client,{'username':agency_admin['username'],'password':admin_password})}"}
    monkeypatch.setitem(app.dependency_overrides,get_artifact_store,lambda:LocalArtifactStore(tmp_path))
    body=dict(requestKey=str(uuid4()),shipmentCode=shipment["shipmentCode"],claimantRole="SENDER",claimantDocument=document,
        categoryCode="SERVICIO",description="Descripción sintética del reclamo",privacyAccepted=True,privacyNoticeVersion="2026-12-02")
    return client,headers,staff,manager,body,shipment


def png():
    content=BytesIO();Image.new("RGB",(2,2),"blue").save(content,format="PNG");return content.getvalue()


def test_claim_public_minimal_private_evidence_and_first_attention(real_client,monkeypatch,tmp_path):
    client,headers,staff,_,body,_=setup_claim(real_client,monkeypatch,tmp_path)
    wrong={**body,"claimantDocument":{"documentType":"DNI","documentNumber":"00999999"}}
    assert client.post("/api/v1/public/claims",json=wrong).status_code==404
    first=client.post("/api/v1/public/claims",json=body)
    assert first.status_code==201
    public=first.json()
    assert "description" not in public and "claimantClientId" not in public
    assert client.post("/api/v1/public/claims",json=body).json()["caseCode"]==public["caseCode"]
    # Reauthorization rotates the upload-only capability; the old one is no longer valid.
    access=client.post("/api/v1/public/claims/evidence-access",json={"caseCode":public["caseCode"],"claimantDocument":body["claimantDocument"]}).json()
    url=f"/api/v1/public/claims/{public['caseCode']}/attachments?extension=png"
    assert client.post(url,headers={"Content-Type":"image/png","X-Claim-Capability":public["uploadToken"]},content=png()).status_code==404
    uploaded=client.post(url,headers={"Content-Type":"image/png","X-Claim-Capability":access["uploadToken"]},content=png())
    assert uploaded.status_code==201 and "objectKey" not in uploaded.json() and uploaded.json()["fileName"]=="evidencia.png"
    summary=client.post("/api/v1/public/claims/search",json={"caseCode":public["caseCode"]}).json()[0]
    assert set(summary)=={"caseCode","createdAt","publicStatus"}
    case=client.get("/api/v1/claims",headers=headers).json()[0];cid=case["claimId"]
    assert client.get(f"/api/v1/claims/{cid}/attachments/{uploaded.json()['attachmentId']}").status_code==401
    assert client.get(f"/api/v1/claims/{cid}/attachments/{uploaded.json()['attachmentId']}",headers=staff).content.startswith(b"\x89PNG")
    assert client.post(f"/api/v1/claims/{cid}/attention",headers=headers,json={"internalNote":"Global no suplanta secretaria"}).status_code==403
    attended=client.post(f"/api/v1/claims/{cid}/attention",headers=staff,json={"internalNote":"Primera atención sintética"})
    assert attended.status_code==200 and attended.json()["firstAttendedAt"] is not None
    assert client.post(f"/api/v1/claims/{cid}/attention",headers=staff,json={"internalNote":"Reintento"}).status_code==200
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ClaimEvent).where(ClaimEvent.event_type=="FIRST_ATTENTION"))==1


def test_monetary_resolution_requires_real_proof_and_independent_agency_admin(real_client,monkeypatch,tmp_path):
    client,headers,staff,manager,body,_=setup_claim(real_client,monkeypatch,tmp_path)
    created=client.post("/api/v1/public/claims",json=body)
    assert created.status_code==201
    cid=client.get("/api/v1/claims",headers=headers).json()[0]["claimId"]
    client.post(f"/api/v1/claims/{cid}/attention",headers=staff,json={"internalNote":"Atención de prueba"})
    proposed=client.post(f"/api/v1/claims/{cid}/resolutions",headers=staff,json={
        "requestKey":str(uuid4()),"resolutionType":"MONETARY","description":"Compensación de prueba","amount":"1.00",
        "currency":"PEN","paymentMethod":"CASH","paymentReference":"SYNTHETIC-ONLY",
    })
    assert proposed.status_code==201
    rid=proposed.json()["resolutions"][0]["resolutionId"]
    target=f"/api/v1/claims/{cid}/resolutions/{rid}/verify"
    assert client.post(target,headers=staff,json={"verified":True}).status_code==403
    assert client.post(target,headers=manager,json={"verified":True}).status_code==409
    state={"expectedStatus":"EN_ATENCION","status":"RESUELTO"}
    assert client.post(f"/api/v1/claims/{cid}/status",headers=staff,json=state).status_code==409
    public=created.json()
    assert client.post(f"/api/v1/public/claims/{public['caseCode']}/attachments?extension=png&resolutionId={rid}",
        headers={"Content-Type":"image/png","X-Claim-Capability":public["uploadToken"]},content=png()).status_code==201
    assert client.post(target,headers=manager,json={"verified":True}).status_code==200
    assert client.post(f"/api/v1/claims/{cid}/status",headers=staff,json=state).status_code==200
    closed=client.post(f"/api/v1/claims/{cid}/status",headers=staff,json={"expectedStatus":"RESUELTO","status":"CERRADO"})
    assert closed.status_code==200 and closed.json()["closedAt"] is not None
    with get_session_factory()() as session:
        assert session.get(Claim,cid).legal_hold is True
        from scripts.purge_expired_claims import purge
        assert purge(session)["eligibleCases"]==0


def test_overdue_alerts_and_explicit_retention_job_use_closed_dates(real_client,monkeypatch,tmp_path):
    from app.modules.claims import service
    from scripts.purge_expired_claims import purge
    client,headers,staff,_,body,_=setup_claim(real_client,monkeypatch,tmp_path)
    real_datetime=datetime
    old=datetime.now(UTC)-timedelta(days=800)
    class Frozen(datetime):
        @classmethod
        def now(cls,tz=None):return old
    monkeypatch.setattr(service,"datetime",Frozen)
    assert client.post("/api/v1/public/claims",json=body).status_code==201
    monkeypatch.setattr(service,"datetime",real_datetime)
    case=client.get("/api/v1/claims",headers=headers).json()[0]
    assert case["overdue"] is True
    cid=case["claimId"]
    old+=timedelta(hours=25)
    monkeypatch.setattr(service,"datetime",Frozen)
    assert client.post(f"/api/v1/claims/{cid}/attention",headers=staff,json={"internalNote":"Atención tardía de fixture"}).status_code==200
    assert client.post(f"/api/v1/claims/{cid}/resolutions",headers=staff,json={
        "requestKey":str(uuid4()),"resolutionType":"NON_MONETARY","description":"Solución no monetaria sintética",
    }).status_code==201
    assert client.post(f"/api/v1/claims/{cid}/status",headers=staff,json={"expectedStatus":"EN_ATENCION","status":"RESUELTO"}).status_code==200
    assert client.post(f"/api/v1/claims/{cid}/status",headers=staff,json={"expectedStatus":"RESUELTO","status":"CERRADO"}).status_code==200
    monkeypatch.setattr(service,"datetime",real_datetime)
    with get_session_factory()() as session:
        result=purge(session)
        assert result["eligibleCases"]==1 and result["mode"]=="dry-run"
        assert session.get(Claim,cid) is not None
        assert purge(session,LocalArtifactStore(tmp_path),execute=True)["eligibleCases"]==1
        assert session.get(Claim,cid) is None


def test_claim_scope_prevents_cross_agency_reads_and_capability_reuse(real_client,monkeypatch,tmp_path):
    client,headers,staff,_,body,shipment=setup_claim(real_client,monkeypatch,tmp_path)
    public=client.post("/api/v1/public/claims",json=body).json()
    case=client.get("/api/v1/claims",headers=headers).json()[0]
    cid=case["claimId"]
    other=client.post("/api/v1/public/claims",json={**body,"requestKey":str(uuid4())}).json()
    assert client.post(f"/api/v1/public/claims/{other['caseCode']}/attachments?extension=png",
        headers={"Content-Type":"image/png","X-Claim-Capability":public["uploadToken"]},content=png()).status_code==404
    roles=role_ids(client,headers)
    other_secretary=identity("otherclaimsec")
    assert client.post(f"/api/v1/agencies/{shipment['destinationAgencyId']}/users",headers=headers,
        json={**other_secretary,"roleId":roles["SECRETARY"]}).status_code==201
    other_actor={"Authorization":f"Bearer {login(client,{k:other_secretary[k] for k in ('username','password')})}"}
    assert client.get("/api/v1/claims",headers=other_actor).json()==[]
    assert client.get(f"/api/v1/claims/{cid}",headers=other_actor).status_code==404
    assert client.post(f"/api/v1/claims/{cid}/attention",headers=other_actor,json={"internalNote":"Intento fuera de alcance"}).status_code==404
    found=client.post("/api/v1/public/claims/search",json={"document":body["claimantDocument"]}).json()
    assert len(found)==2 and all(set(row)=={"caseCode","createdAt","publicStatus"} for row in found)


@pytest.mark.parametrize("verified", [True, False])
def test_inactive_agency_cannot_verify_or_reject_compensation(real_client,monkeypatch,tmp_path,verified):
    client,headers,staff,manager,body,shipment=setup_claim(real_client,monkeypatch,tmp_path)
    assert client.post("/api/v1/public/claims",json=body).status_code==201
    cid=client.get("/api/v1/claims",headers=headers).json()[0]["claimId"]
    assert client.post(f"/api/v1/claims/{cid}/attention",headers=staff,
        json={"internalNote":"Atención sintética"}).status_code==200
    proposed=client.post(f"/api/v1/claims/{cid}/resolutions",headers=staff,json={
        "requestKey":str(uuid4()),"resolutionType":"MONETARY","description":"Compensación sintética",
        "amount":"1.00","currency":"PEN","paymentMethod":"CASH","paymentReference":"SYNTHETIC-REVIEW",
    })
    assert proposed.status_code==201
    rid=proposed.json()["resolutions"][0]["resolutionId"]
    assert client.post(f"/api/v1/claims/{cid}/attachments?extension=png&resolutionId={rid}",
        headers={**staff,"Content-Type":"image/png"},content=png()).status_code==201
    aid=shipment["originAgencyId"]
    assert client.post(f"/api/v1/agencies/{aid}/deactivate",headers=headers).status_code==200
    # Inactive-agency configuration access is legitimate, operational verification is not.
    assert client.get("/api/v1/auth/me",headers=manager).status_code==200
    assert client.get(f"/api/v1/agencies/{aid}",headers=manager).status_code==200
    target=f"/api/v1/claims/{cid}/resolutions/{rid}/verify"
    result=client.post(target,headers=manager,json={"verified":verified})
    assert result.status_code==403
    case=client.get(f"/api/v1/claims/{cid}",headers=headers).json()
    assert case["resolutions"][0]["verificationStatus"]=="PENDING"
    assert not any(e["eventType"]=="COMPENSATION_VERIFIED" for e in case["events"])
    assert client.post(f"/api/v1/agencies/{aid}/activate",headers=headers).status_code==200
    result=client.post(target,headers=manager,json={"verified":verified})
    assert result.status_code==200
    assert result.json()["resolutions"][0]["verificationStatus"]==("VERIFIED" if verified else "REJECTED")
