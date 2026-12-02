from datetime import UTC, datetime
import hmac
import secrets
from typing import Annotated, Literal
from uuid import UUID
from fastapi import APIRouter,Depends,Path,Query
from pydantic import Field,field_validator,model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.core.database import DbSession
from app.core.errors import AuthError
from app.core.schemas import ApiSchema,ApiResponseSchema
from app.modules.agencies.models import Agency
from app.modules.agencies.operations import require_operational_agency
from app.modules.clients.models import Client
from app.modules.identity.dependencies import require_permission
from app.modules.pickups.models import Pickup,PickupEvent
from app.modules.shipments.service import fingerprint,require_origin

Status=Literal["REQUESTED","ACCEPTED","EN_ROUTE","COLLECTED","CANCELED"]
TRANSITIONS={"REQUESTED":{"ACCEPTED","CANCELED"},"ACCEPTED":{"EN_ROUTE","CANCELED"},"EN_ROUTE":{"COLLECTED","CANCELED"}}
router=APIRouter(tags=["Recojos externos"])
Read=Annotated[object,Depends(require_permission("PICKUPS_READ"))]
Manage=Annotated[object,Depends(require_permission("PICKUPS_MANAGE"))]


class Create(ApiSchema):
    request_key: UUID
    origin_agency_id: Annotated[int,Field(ge=1)]
    requester_client_id: Annotated[int,Field(ge=1)]
    pickup_address: Annotated[str,Field(min_length=3,max_length=255)]

    @field_validator("pickup_address")
    @classmethod
    def address(cls,value):
        value=" ".join(value.split())
        if len(value)<3:
            raise ValueError("Indica una dirección de recojo.")
        return value


class Update(ApiSchema):
    expected_status: Status
    status: Status
    cancellation_reason: Literal["CLIENT_CANCELLED","UNAVAILABLE","ADDRESS_NOT_FOUND"] | None=None

    @model_validator(mode="after")
    def cancel_reason(self):
        if (self.status=="CANCELED") != (self.cancellation_reason is not None):
            raise ValueError("La cancelación requiere un motivo; otros estados no lo admiten.")
        return self


class Response(ApiResponseSchema):
    pickup_id: int
    pickup_code: str
    origin_agency_id: int
    requester_client_id: int
    pickup_address: str
    contact_phone: str
    status: Status
    cancellation_reason: str | None
    created_at: datetime
    updated_at: datetime


def fail(message):
    raise AuthError("PICKUP_CONFLICT",message,status_code=409)


@router.get("/pickups",response_model=list[Response],summary="Consultar recojos de agencia")
def pickups(session: DbSession,actor: Read,offset: Annotated[int,Query(ge=0)]=0,limit: Annotated[int,Query(ge=1,le=100)]=50):
    statement=select(Pickup).order_by(Pickup.pickup_id.desc()).offset(offset).limit(limit)
    if actor.role.role_name!="ADMIN":
        statement=statement.where(Pickup.origin_agency_id==actor.agency_id)
    return list(session.scalars(statement))


@router.post("/pickups",response_model=Response,status_code=201,summary="Registrar solicitud de recojo")
def create(payload: Create,session: DbSession,actor: Manage):
    require_operational_agency(session,actor)
    require_origin(actor,payload.origin_agency_id)
    digest=fingerprint(payload)
    old=session.scalar(select(Pickup).where(Pickup.request_key==str(payload.request_key)))
    if old:
        if not hmac.compare_digest(old.request_fingerprint,digest):
            fail("La clave de solicitud ya se utilizó con datos distintos.")
        return old
    agency=session.scalar(select(Agency).where(Agency.agency_id==payload.origin_agency_id).with_for_update())
    customer=session.get(Client,payload.requester_client_id)
    if agency is None or agency.status!="ACTIVA" or customer is None:
        fail("El recojo requiere agencia activa y cliente registrado.")
    pickup=Pickup(**payload.model_dump(exclude={"request_key"}),request_key=str(payload.request_key),
        request_fingerprint=digest,pickup_code="RC"+secrets.token_hex(12).upper(),contact_phone=customer.phone,status="REQUESTED")
    try:
        session.add(pickup);session.flush()
        session.add(PickupEvent(pickup_id=pickup.pickup_id,to_status="REQUESTED",actor_user_id=actor.user_id))
        session.commit()
    except IntegrityError:
        session.rollback()
        old=session.scalar(select(Pickup).where(Pickup.request_key==str(payload.request_key)))
        if old and hmac.compare_digest(old.request_fingerprint,digest):
            return old
        fail("La solicitud entró en conflicto; no se registró parcialmente.")
    return pickup


@router.post("/pickups/{pickup_id}/status",response_model=Response,summary="Actualizar recojo mediante transición")
def update(pickup_id: Annotated[int,Path(ge=1)],payload: Update,session: DbSession,actor: Manage):
    require_operational_agency(session,actor)
    statement=select(Pickup).where(Pickup.pickup_id==pickup_id)
    if actor.role.role_name!="ADMIN":
        statement=statement.where(Pickup.origin_agency_id==actor.agency_id)
    pickup=session.scalar(statement.with_for_update())
    if pickup is None:
        raise AuthError("RESOURCE_NOT_FOUND","No se encontró el recojo autorizado.",status_code=404)
    if pickup.status==payload.status and pickup.cancellation_reason==payload.cancellation_reason:
        return pickup
    if pickup.status!=payload.expected_status or payload.status not in TRANSITIONS.get(pickup.status,set()):
        fail("La transición del recojo no está permitida o su estado cambió.")
    previous=pickup.status
    pickup.status=payload.status;pickup.cancellation_reason=payload.cancellation_reason;pickup.updated_at=datetime.now(UTC)
    session.add(PickupEvent(pickup_id=pickup_id,from_status=previous,to_status=pickup.status,actor_user_id=actor.user_id))
    session.commit()
    return pickup
