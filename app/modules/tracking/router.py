from typing import Annotated
from fastapi import APIRouter, Depends, Path, Request, Response
from sqlalchemy import select
from app.core.database import DbSession
from app.core.errors import AuthError
from app.core.public_limits import enforce_public_limit, enforce_subject_limit
from app.modules.agencies.operations import require_operational_agency
from app.modules.identity.dependencies import require_permission
from app.modules.shipments.schemas import ShipmentResponse
from app.modules.tracking import service
from app.modules.tracking.models import Delivery
from app.modules.tracking.schemas import DeliveryInput, DeliveryResponse, PublicTracking

router = APIRouter(tags=["Tracking y entrega"])
Deliver = Annotated[object, Depends(require_permission("DELIVERIES_CREATE"))]
Read = Annotated[object, Depends(require_permission("SHIPMENTS_READ"))]
ShipmentId = Annotated[int, Path(ge=1)]


async def tracking_quota(request: Request):
    await enforce_public_limit(request, "tracking", limit=30, window=60)


@router.get("/public/tracking/{shipment_code}", response_model=PublicTracking, summary="Consultar tracking público mínimo", dependencies=[Depends(tracking_quota)])
def tracking(shipment_code: Annotated[str, Path(pattern=r"^L[0-9]{9,14}$")], session: DbSession, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return service.public_tracking(session, shipment_code)


@router.post("/shipments/{shipment_id}/arrive", response_model=ShipmentResponse, summary="Recibir envío en destino")
def arrive(shipment_id: ShipmentId, session: DbSession, actor: Deliver):
    require_operational_agency(session, actor)
    return service.arrive(session, actor, shipment_id)


@router.post("/shipments/{shipment_id}/delivery", response_model=DeliveryResponse, summary="Validar entrega en destino")
async def deliver(shipment_id: ShipmentId, payload: DeliveryInput, session: DbSession, actor: Deliver):
    require_operational_agency(session, actor)
    service.destination_shipment(session, actor, shipment_id)
    # A four-digit PIN requires a shared limit independent of account or IP.
    await enforce_subject_limit("delivery", str(shipment_id), limit=5, window=900)
    return service.confirm_delivery(session, actor, shipment_id, payload)


@router.get("/shipments/{shipment_id}/delivery", response_model=DeliveryResponse, summary="Consultar evidencia de entrega")
def delivery(shipment_id: ShipmentId, session: DbSession, actor: Read):
    service.shipping.scoped_shipment(session, actor, shipment_id)
    evidence = session.scalar(select(Delivery).where(Delivery.shipment_id == shipment_id))
    if evidence is None:
        raise AuthError("RESOURCE_NOT_FOUND", "No se registró una entrega.", status_code=404)
    return evidence


@router.get("/shipments/{shipment_id}/label", summary="Generar etiqueta QR autorizada")
def label(shipment_id: ShipmentId, session: DbSession, actor: Read):
    return Response(service.qr_label(session, actor, shipment_id), media_type="image/svg+xml",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
                             "Content-Disposition": f'attachment; filename="etiqueta-{shipment_id}.svg"'})
