from datetime import UTC,datetime
from typing import Annotated,Literal
from fastapi import APIRouter,Depends,Header,Path,Query,Request,Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from app.core.artifacts import get_artifact_store,verified_bytes
from app.core.database import DbSession
from app.core.errors import AuthError
from app.core.images import MAX_IMAGE_BYTES,sanitize_image
from app.core.public_limits import enforce_public_limit
from app.modules.agencies.operations import require_operational_agency
from app.modules.claims import service
from app.modules.claims.models import Claim,ClaimAttachment
from app.modules.claims.schemas import (AttachmentResponse,Attention,ClaimCreate,ClaimResponse,PublicAccess,PublicClaimCreated,
    PublicClaimSummary,PublicLookup,ResolutionCreate,StatusChange,Verification)
from app.modules.identity.dependencies import require_permission
from app.modules.shipments.models import Shipment

def no_cache(response: Response):
    response.headers["Cache-Control"]="private, no-store"


router=APIRouter(tags=["Reclamos"],dependencies=[Depends(no_cache)])
Read=Annotated[object,Depends(require_permission("CLAIMS_READ"))]
Manage=Annotated[object,Depends(require_permission("CLAIMS_MANAGE"))]
Verify=Annotated[object,Depends(require_permission("CLAIMS_VERIFY"))]
Store=Annotated[object,Depends(get_artifact_store)]
ClaimId=Annotated[int,Path(ge=1)]
CaseCode=Annotated[str,Path(pattern=r"^CL[A-F0-9]{24}$")]
Extension=Annotated[Literal["jpg","jpeg","png","webp"],Query()]
Capability=Annotated[str,Header(alias="X-Claim-Capability",min_length=64,max_length=64)]


async def quota(request: Request):
    await enforce_public_limit(request,"claims",limit=20,window=900)


async def raw_image(request: Request,extension):
    content=bytearray()
    async for chunk in request.stream():
        if len(content)+len(chunk)>MAX_IMAGE_BYTES:
            raise AuthError("IMAGE_TOO_LARGE","La imagen excede 10 MiB.",status_code=413)
        content.extend(chunk)
    mime=request.headers.get("content-type","").split(";")[0].strip().lower()
    return await run_in_threadpool(sanitize_image,bytes(content),mime,extension)


@router.post("/public/claims",response_model=PublicClaimCreated,status_code=201,summary="Registrar reclamo público validado",dependencies=[Depends(quota)])
def public_create(payload: ClaimCreate,session: DbSession):
    return service.create(session,payload)


@router.post("/public/claims/search",response_model=list[PublicClaimSummary],summary="Consultar resumen público limitado",dependencies=[Depends(quota)])
def public_lookup(payload: PublicLookup,session: DbSession,response: Response):
    response.headers["Cache-Control"]="no-store"
    return service.public_lookup(session,payload)


@router.post("/public/claims/evidence-access",response_model=PublicClaimCreated,summary="Autorizar evidencia del titular",dependencies=[Depends(quota)])
def public_access(payload: PublicAccess,session: DbSession,response: Response):
    response.headers["Cache-Control"]="no-store"
    return service.public_access(session,payload)


@router.post("/public/claims/{case_code}/attachments",response_model=AttachmentResponse,status_code=201,summary="Adjuntar imagen pública autorizada",dependencies=[Depends(quota)])
async def public_upload(case_code: CaseCode,request: Request,extension: Extension,token: Capability,session: DbSession,store: Store,
                        resolution_id: Annotated[int | None,Query(alias="resolutionId",ge=1)]=None):
    claim=service.capability_scope(session,case_code,token)
    content=await raw_image(request,extension)
    return service.add_attachment(session,claim,content,store,resolution_id=resolution_id)


@router.get("/claims",response_model=list[ClaimResponse],summary="Consultar reclamos y alertas")
def claims(session: DbSession,actor: Read,offset: Annotated[int,Query(ge=0)]=0,limit: Annotated[int,Query(ge=1,le=50)]=50,
           shipment_code: Annotated[str | None,Query(alias="shipmentCode",pattern=r"^L[0-9]{9,14}$")]=None):
    statement=select(Claim)
    if actor.role.role_name!="ADMIN":
        statement=statement.where(Claim.handling_agency_id==actor.agency_id)
    if shipment_code:
        statement=statement.join(Shipment,Shipment.shipment_id==Claim.shipment_id).where(Shipment.shipment_code==shipment_code)
    return [service.response(session,c) for c in session.scalars(statement.order_by(Claim.claim_id.desc()).offset(offset).limit(limit))]


@router.post("/claims",response_model=ClaimResponse,status_code=201,summary="Registrar reclamo presencial validado")
def internal_create(payload: ClaimCreate,session: DbSession,actor: Manage):
    require_operational_agency(session,actor)
    return service.create(session,payload,actor)


@router.get("/claims/{claim_id}",response_model=ClaimResponse,summary="Consultar expediente interno autorizado")
def claim(claim_id: ClaimId,session: DbSession,actor: Read):
    return service.response(session,service.scoped(session,actor,claim_id))


@router.post("/claims/{claim_id}/attention",response_model=ClaimResponse,summary="Registrar primera atención responsable")
def attention(claim_id: ClaimId,payload: Attention,session: DbSession,actor: Manage):
    require_operational_agency(session,actor)
    return service.attend(session,actor,claim_id,payload)


@router.post("/claims/{claim_id}/status",response_model=ClaimResponse,summary="Transicionar expediente con validación")
def status(claim_id: ClaimId,payload: StatusChange,session: DbSession,actor: Manage):
    require_operational_agency(session,actor)
    return service.change_status(session,actor,claim_id,payload)


@router.post("/claims/{claim_id}/resolutions",response_model=ClaimResponse,status_code=201,summary="Registrar resolución sin autocertificar")
def resolution(claim_id: ClaimId,payload: ResolutionCreate,session: DbSession,actor: Manage):
    require_operational_agency(session,actor)
    return service.resolve(session,actor,claim_id,payload)


@router.post("/claims/{claim_id}/resolutions/{resolution_id}/verify",response_model=ClaimResponse,summary="Verificar compensación con separación")
def verify(claim_id: ClaimId,resolution_id: Annotated[int,Path(ge=1)],payload: Verification,session: DbSession,actor: Verify,store: Store):
    require_operational_agency(session,actor,lock=True)
    return service.verify(session,actor,claim_id,resolution_id,payload,store)


@router.post("/claims/{claim_id}/attachments",response_model=AttachmentResponse,status_code=201,summary="Adjuntar evidencia interna saneada")
async def upload(claim_id: ClaimId,request: Request,extension: Extension,session: DbSession,actor: Manage,store: Store,
                 resolution_id: Annotated[int | None,Query(alias="resolutionId",ge=1)]=None):
    require_operational_agency(session,actor);service.require_role(actor,"SECRETARY")
    claim=service.scoped(session,actor,claim_id,lock=True)
    content=await raw_image(request,extension)
    return service.add_attachment(session,claim,content,store,actor=actor,resolution_id=resolution_id)


@router.get("/claims/{claim_id}/attachments/{attachment_id}",summary="Descargar evidencia por alcance")
def download(claim_id: ClaimId,attachment_id: Annotated[int,Path(ge=1)],session: DbSession,actor: Read,store: Store):
    claim=service.scoped(session,actor,claim_id)
    attachment=session.get(ClaimAttachment,attachment_id)
    if attachment is None or attachment.claim_id!=claim_id or (
        attachment.delete_after is not None and datetime.now(UTC)>=attachment.delete_after and not claim.legal_hold
    ):service.absent()
    return Response(verified_bytes(store,attachment.object_key,attachment.sha256),media_type="image/png",
        headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
                 "Content-Disposition":f'attachment; filename="evidencia-{attachment_id}.png"'})
