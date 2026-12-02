from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy import or_, select

from app.core.config import get_settings
from app.core.database import DbSession
from app.core.public_limits import enforce_public_limit
from app.modules.agencies.operations import require_operational_agency
from app.modules.identity.dependencies import require_permission
from app.modules.shipments import service
from app.modules.shipments.models import Shipment
from app.modules.shipments.schemas import CancellationInput, InternalShipmentCreate, PreRegistrationResponse, PublicPreRegistration, ShipmentResponse, ShipmentUpdate

router = APIRouter(tags=["Envíos"])
ReadShipments = Annotated[object, Depends(require_permission("SHIPMENTS_READ"))]
CreateShipments = Annotated[object, Depends(require_permission("SHIPMENTS_CREATE"))]
UpdateShipments = Annotated[object, Depends(require_permission("SHIPMENTS_UPDATE"))]
CancelShipments = Annotated[object, Depends(require_permission("SHIPMENTS_CANCEL"))]
ShipmentId = Annotated[int, Path(ge=1)]


@router.get("/shipments", response_model=list[ShipmentResponse], summary="Listar envíos autorizados")
def list_shipments(session: DbSession, actor: ReadShipments, offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=100)] = 50):
    statement = select(Shipment).order_by(Shipment.shipment_id.desc()).offset(offset).limit(limit)
    if actor.role.role_name != "ADMIN":
        statement = statement.where(or_(Shipment.origin_agency_id == actor.agency_id, Shipment.destination_agency_id == actor.agency_id))
    shipments = list(session.scalars(statement.with_for_update()))
    changed = [service.expire_one(session, shipment, datetime.now(UTC)) for shipment in shipments]
    if any(changed):
        session.commit()
    return [service.response(session, shipment) for shipment in shipments]


@router.get("/shipments/{shipment_id}", response_model=ShipmentResponse, summary="Consultar envío autorizado")
def get_shipment(shipment_id: ShipmentId, session: DbSession, actor: ReadShipments):
    return service.get_shipment(session, actor, shipment_id)


@router.post("/shipments/cash-on-delivery", response_model=ShipmentResponse, status_code=201, summary="Admitir envío con contraentrega")
def create_shipment(payload: InternalShipmentCreate, session: DbSession, actor: CreateShipments):
    require_operational_agency(session, actor)
    return service.register_cash_on_delivery(session, actor, payload)


@router.put("/shipments/{shipment_id}", response_model=ShipmentResponse, summary="Corregir envío modificable")
def update_shipment(shipment_id: ShipmentId, payload: ShipmentUpdate, session: DbSession, actor: UpdateShipments):
    require_operational_agency(session, actor)
    return service.update_shipment(session, actor, shipment_id, payload)


@router.post("/shipments/{shipment_id}/admit", response_model=ShipmentResponse, summary="Admitir pre-registro vigente")
def admit_shipment(shipment_id: ShipmentId, session: DbSession, actor: CreateShipments):
    require_operational_agency(session, actor)
    return service.admit_pre_registration(session, actor, shipment_id)


@router.post("/shipments/{shipment_id}/cancel", response_model=ShipmentResponse, summary="Anular pre-registro elegible")
def cancel_shipment(shipment_id: ShipmentId, payload: CancellationInput, session: DbSession, actor: CancelShipments):
    return service.cancel_pre_registration(session, actor, shipment_id, payload)


async def preregistration_quota(request: Request):
    settings = get_settings()
    await enforce_public_limit(request, "preregistrations", limit=settings.public_preregistration_limit, window=settings.public_preregistration_window_seconds)


@router.post("/public/pre-registrations", response_model=PreRegistrationResponse, status_code=201, summary="Crear pre-registro público", dependencies=[Depends(preregistration_quota)])
def public_preregistration(payload: PublicPreRegistration, session: DbSession):
    return service.preregister(session, payload)
