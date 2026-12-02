import calendar
from datetime import UTC,datetime,timedelta
import hashlib
import hmac
import secrets
from sqlalchemy import select,func
from sqlalchemy.exc import IntegrityError
from app.core.artifacts import verified_bytes
from app.core.errors import AuthError
from app.modules.claims.models import Claim,ClaimAttachment,ClaimEvent,ClaimResolution
from app.modules.claims.schemas import ClaimResponse,PublicClaimCreated,PublicClaimSummary,AttachmentResponse,ResolutionResponse,ClaimEventResponse
from app.modules.clients.models import Client
from app.modules.shipments.models import Shipment
from app.modules.shipments.service import fingerprint

GENERAL={"RECIBIDO":"Recibido","EN_ATENCION":"En atención","ESPERA_EVIDENCIA":"En atención","RESUELTO":"Resuelto","CERRADO":"Resuelto"}
TRANSITIONS={"EN_ATENCION":{"ESPERA_EVIDENCIA","RESUELTO"},"ESPERA_EVIDENCIA":{"EN_ATENCION"},"RESUELTO":{"CERRADO"}}


def conflict(message):
    raise AuthError("CLAIM_CONFLICT",message,status_code=409)


def absent():
    raise AuthError("RESOURCE_NOT_FOUND","No se encontró el caso o vínculo autorizado.",status_code=404)


def require_role(actor,role):
    if actor.role.role_name!=role:
        raise AuthError("AUTH_FORBIDDEN","Esta operación requiere el rol responsable de la agencia.",status_code=403)


def scoped(session,actor,cid,*,lock=False):
    statement=select(Claim).where(Claim.claim_id==cid)
    if actor.role.role_name!="ADMIN":
        statement=statement.where(Claim.handling_agency_id==actor.agency_id)
    claim=session.scalar(statement.with_for_update() if lock else statement)
    if claim is None:absent()
    return claim


def event(session,claim,kind,actor=None,previous=None,note=None):
    session.add(ClaimEvent(claim_id=claim.claim_id,event_type=kind,actor_user_id=actor.user_id if actor else None,
        from_status=previous,to_status=claim.status,internal_note=note,occurred_at=datetime.now(UTC)))


def summary(claim):
    return PublicClaimSummary(case_code=claim.case_code,created_at=claim.created_at,public_status=GENERAL[claim.status])


def response(session,claim):
    special={"overdue","resolutions","attachments","events"}
    return ClaimResponse(**{field:getattr(claim,field) for field in ClaimResponse.model_fields if field not in special},
        overdue=claim.first_attended_at is None and datetime.now(UTC)>=claim.response_due_at,
        resolutions=[ResolutionResponse.model_validate(r) for r in session.scalars(select(ClaimResolution).where(ClaimResolution.claim_id==claim.claim_id).order_by(ClaimResolution.resolution_id))],
        attachments=[AttachmentResponse.model_validate(a) for a in session.scalars(select(ClaimAttachment).where(ClaimAttachment.claim_id==claim.claim_id).order_by(ClaimAttachment.attachment_id))],
        events=[ClaimEventResponse.model_validate(e) for e in reversed(list(session.scalars(select(ClaimEvent).where(
            ClaimEvent.claim_id==claim.claim_id).order_by(ClaimEvent.claim_event_id.desc()).limit(100))))])


def matches(client,document):
    return client is not None and client.document_type==document.document_type and hmac.compare_digest(client.document_number,document.document_number)


def issue_capability(claim):
    token=secrets.token_hex(32)
    claim.upload_token_hash=hashlib.sha256(token.encode()).hexdigest()
    claim.upload_token_expires_at=datetime.now(UTC)+timedelta(minutes=15)
    return token


def public_created(claim,token):
    return PublicClaimCreated(**summary(claim).model_dump(),upload_token=token,upload_token_expires_at=claim.upload_token_expires_at)


def create(session,payload,actor=None):
    if actor:require_role(actor,"SECRETARY")
    shipment=session.scalar(select(Shipment).where(Shipment.shipment_code==payload.shipment_code))
    if shipment is None:absent()
    client_id=shipment.sender_client_id if payload.claimant_role=="SENDER" else shipment.receiver_client_id
    if not matches(session.get(Client,client_id),payload.claimant_document):absent()
    source="IN_PERSON" if actor else "WEB"
    agency_id=actor.agency_id if actor else shipment.origin_agency_id
    digest=fingerprint(payload)
    old=session.scalar(select(Claim).where(Claim.request_key==str(payload.request_key)).with_for_update())
    if old:
        if not hmac.compare_digest(old.request_fingerprint,digest) or old.source!=source or old.handling_agency_id!=agency_id:
            conflict("La clave de solicitud ya se utilizó con otro caso o contexto.")
        if actor:return response(session,old)
        if old.status=="CERRADO":conflict("El caso ya está registrado y cerrado; consulta su resumen.")
        token=issue_capability(old);session.commit()
        return public_created(old,token)
    now=datetime.now(UTC)
    claim=Claim(request_key=str(payload.request_key),request_fingerprint=digest,case_code="CL"+secrets.token_hex(12).upper(),
        shipment_id=shipment.shipment_id,handling_agency_id=agency_id,claimant_client_id=client_id,claimant_role=payload.claimant_role,
        source=source,category_code=payload.category_code,description=payload.description,requested_solution=payload.requested_solution,
        status="RECIBIDO",response_due_at=now+timedelta(hours=24),privacy_notice_version=payload.privacy_notice_version,
        privacy_notice_accepted_at=now,created_by_user_id=actor.user_id if actor else None,created_at=now,updated_at=now,legal_hold=False)
    token=issue_capability(claim) if not actor else None
    try:
        session.add(claim);session.flush();event(session,claim,"CREATED",actor)
        session.commit()
    except IntegrityError:
        session.rollback()
        old=session.scalar(select(Claim).where(Claim.request_key==str(payload.request_key)))
        if old and hmac.compare_digest(old.request_fingerprint,digest) and old.source==source and old.handling_agency_id==agency_id:
            return create(session,payload,actor)
        conflict("No se pudo registrar el caso sin duplicarlo.")
    return response(session,claim) if actor else public_created(claim,token)


def public_lookup(session,payload):
    statement=select(Claim)
    if payload.case_code:
        statement=statement.where(Claim.case_code==payload.case_code)
    else:
        document=payload.document
        statement=statement.join(Client,Client.client_id==Claim.claimant_client_id).where(
            Client.document_type==document.document_type,Client.document_number==document.document_number)
    # Bounded public results contain only the three approved summary fields.
    return [summary(c) for c in session.scalars(statement.order_by(Claim.claim_id.desc()).limit(50))]


def public_access(session,payload):
    claim=session.scalar(select(Claim).where(Claim.case_code==payload.case_code).with_for_update())
    if claim is None or not matches(session.get(Client,claim.claimant_client_id),payload.claimant_document):absent()
    if claim.status=="CERRADO":conflict("El expediente está cerrado.")
    token=issue_capability(claim);session.commit()
    return public_created(claim,token)


def capability_scope(session,case_code,token):
    claim=session.scalar(select(Claim).where(Claim.case_code==case_code).with_for_update())
    supplied=hashlib.sha256(token.encode()).hexdigest()
    if claim is None or claim.upload_token_hash is None or claim.upload_token_expires_at is None or (
        datetime.now(UTC)>=claim.upload_token_expires_at or not hmac.compare_digest(supplied,claim.upload_token_hash)
    ):absent()
    return claim


def attend(session,actor,cid,payload):
    require_role(actor,"SECRETARY")
    claim=scoped(session,actor,cid,lock=True)
    if claim.first_attended_at is not None:return response(session,claim)
    if claim.status!="RECIBIDO":conflict("El caso no admite primera atención.")
    now=datetime.now(UTC)
    if now>=claim.response_due_at:event(session,claim,"SLA_EXPIRED",previous=claim.status)
    previous=claim.status
    claim.first_attended_at=now;claim.status="EN_ATENCION";claim.updated_at=now
    event(session,claim,"FIRST_ATTENTION",actor,previous,payload.internal_note)
    session.commit()
    return response(session,claim)


def can_resolve(session,claim):
    latest=session.scalar(select(ClaimResolution).where(ClaimResolution.claim_id==claim.claim_id).order_by(ClaimResolution.resolution_id.desc()).limit(1))
    if latest is None or latest.verification_status not in {"VERIFIED","NOT_REQUIRED"}:
        conflict("La resolución requiere una solución válida y, si es monetaria, evidencia de pago verificada.")
    if session.scalar(select(ClaimResolution.resolution_id).where(ClaimResolution.claim_id==claim.claim_id,
        ClaimResolution.resolution_type=="MONETARY",ClaimResolution.verification_status=="PENDING").limit(1)):
        conflict("Hay compensación monetaria pendiente de verificación.")


def change_status(session,actor,cid,payload):
    require_role(actor,"SECRETARY")
    claim=scoped(session,actor,cid,lock=True)
    if claim.status==payload.status:return response(session,claim)
    if claim.status!=payload.expected_status or payload.status not in TRANSITIONS.get(claim.status,set()):
        conflict("La transición del reclamo no está permitida o el caso cambió.")
    if payload.status=="RESUELTO":can_resolve(session,claim)
    previous=claim.status
    claim.status=payload.status;claim.updated_at=datetime.now(UTC)
    if claim.status=="CERRADO":
        claim.closed_at=claim.updated_at
        year=claim.closed_at.year+2
        deadline=claim.closed_at.replace(year=year,day=min(claim.closed_at.day,calendar.monthrange(year,claim.closed_at.month)[1]))
        for attachment in session.scalars(select(ClaimAttachment).where(ClaimAttachment.claim_id==cid)):
            attachment.delete_after=deadline
        claim.upload_token_hash=None;claim.upload_token_expires_at=None
    event(session,claim,"STATUS_CHANGED",actor,previous)
    session.commit()
    return response(session,claim)


def resolve(session,actor,cid,payload):
    require_role(actor,"SECRETARY")
    claim=scoped(session,actor,cid,lock=True)
    digest=fingerprint(payload)
    old=session.scalar(select(ClaimResolution).where(ClaimResolution.request_key==str(payload.request_key)))
    if old:
        if old.claim_id!=cid or not hmac.compare_digest(old.request_fingerprint,digest):conflict("La clave ya pertenece a otra resolución.")
        return response(session,claim)
    if claim.status!="EN_ATENCION":conflict("Registra la primera atención antes de proponer resolución.")
    if session.scalar(select(ClaimResolution.resolution_id).where(ClaimResolution.claim_id==cid,ClaimResolution.verification_status=="PENDING").limit(1)):
        conflict("Verifica o rechaza la compensación pendiente antes de registrar otra solución.")
    resolution=ClaimResolution(**payload.model_dump(exclude={"request_key"}),request_key=str(payload.request_key),
        request_fingerprint=digest,claim_id=cid,recorded_by_user_id=actor.user_id,
        verification_status="PENDING" if payload.resolution_type=="MONETARY" else "NOT_REQUIRED")
    if payload.resolution_type=="MONETARY":claim.legal_hold=True
    session.add(resolution);event(session,claim,"RESOLUTION_RECORDED",actor,claim.status)
    session.commit()
    return response(session,claim)


def add_attachment(session,claim,content,store,*,actor=None,resolution_id=None):
    if claim.status=="CERRADO":conflict("No se adjuntan archivos a un expediente cerrado.")
    purpose="RESOLUTION_PROOF" if resolution_id is not None else "CLAIM_EVIDENCE"
    if resolution_id is not None:
        resolution=session.get(ClaimResolution,resolution_id)
        if resolution is None or resolution.claim_id!=claim.claim_id or resolution.verification_status!="PENDING":
            conflict("La evidencia no corresponde a una resolución monetaria pendiente del caso.")
    if (session.scalar(select(func.count()).select_from(ClaimAttachment).where(ClaimAttachment.claim_id==claim.claim_id)) or 0)>=50:
        conflict("El caso alcanzó el límite de 50 imágenes.")
    digest=hashlib.sha256(content).hexdigest()
    old=session.scalar(select(ClaimAttachment).where(ClaimAttachment.claim_id==claim.claim_id,
        ClaimAttachment.attachment_purpose==purpose,ClaimAttachment.resolution_id==resolution_id,ClaimAttachment.sha256==digest))
    if old:return AttachmentResponse.model_validate(old)
    key=store.put(content,"image/png")
    attachment=ClaimAttachment(claim_id=claim.claim_id,resolution_id=resolution_id,uploaded_by_user_id=actor.user_id if actor else None,
        attachment_purpose=purpose,object_key=key,file_name="evidencia.png",content_type="image/png",file_size_bytes=len(content),sha256=digest)
    try:
        session.add(attachment);event(session,claim,"EVIDENCE_ADDED",actor,claim.status)
        session.commit();session.refresh(attachment)
    except Exception:
        session.rollback();store.delete(key);raise
    return AttachmentResponse.model_validate(attachment)


def verify(session,actor,cid,rid,payload,store):
    require_role(actor,"AGENCY_ADMIN")
    claim=scoped(session,actor,cid,lock=True)
    resolution=session.get(ClaimResolution,rid)
    if resolution is None or resolution.claim_id!=cid:absent()
    if resolution.recorded_by_user_id==actor.user_id:
        raise AuthError("AUTH_FORBIDDEN","La persona que registró la resolución no puede verificarla.",status_code=403)
    desired="VERIFIED" if payload.verified else "REJECTED"
    if resolution.verification_status==desired:return response(session,claim)
    if claim.status!="EN_ATENCION" or resolution.resolution_type!="MONETARY" or resolution.verification_status!="PENDING":
        conflict("La resolución no admite esa verificación.")
    if payload.verified:
        proof=session.scalar(select(ClaimAttachment).where(ClaimAttachment.claim_id==cid,ClaimAttachment.resolution_id==rid,
            ClaimAttachment.attachment_purpose=="RESOLUTION_PROOF").order_by(ClaimAttachment.attachment_id.desc()).limit(1))
        if proof is None:conflict("Adjunta y revisa la evidencia del pago antes de verificar la compensación.")
        verified_bytes(store,proof.object_key,proof.sha256)
    resolution.verification_status=desired;resolution.verified_by_user_id=actor.user_id;resolution.verified_at=datetime.now(UTC)
    event(session,claim,"COMPENSATION_VERIFIED",actor,claim.status,note=desired)
    session.commit()
    return response(session,claim)
