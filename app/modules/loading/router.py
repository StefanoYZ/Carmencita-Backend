from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.core.database import DbSession
from app.core.errors import AuthError
from app.modules.agencies.operations import require_operational_agency
from app.modules.identity.dependencies import require_permission
from app.modules.loading import service
from app.modules.loading.models import LoadOrder, Truck
from app.modules.loading.schemas import AssociateShipment, OrderCreate, OrderResponse, RevisionInput, TrainingInput, TruckCreate, TruckResponse

router = APIRouter(tags=["Carga y acomodo"])
Read = Annotated[object, Depends(require_permission("LOAD_ORDERS_READ"))]
Manage = Annotated[object, Depends(require_permission("LOAD_ORDERS_MANAGE"))]
Train = Annotated[object, Depends(require_permission("LOAD_TRAIN"))]
Fleet = Annotated[object, Depends(require_permission("TRUCKS_MANAGE"))]
OrderId = Annotated[int, Path(ge=1)]


@router.get("/trucks", response_model=list[TruckResponse], summary="Consultar vehículos de carga")
def trucks(session: DbSession, actor: Read):
    return list(session.scalars(select(Truck).order_by(Truck.truck_id).limit(100)))


@router.post("/trucks", response_model=TruckResponse, status_code=201, summary="Registrar vehículo de carga")
def create_truck(payload: TruckCreate, session: DbSession, actor: Fleet):
    truck = Truck(**payload.model_dump())
    session.add(truck)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise AuthError("RESOURCE_CONFLICT", "El código de vehículo ya existe.", status_code=409) from None
    return truck


@router.get("/load-orders", response_model=list[OrderResponse], summary="Consultar órdenes de carga")
def orders(session: DbSession, actor: Read, offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=50)] = 50):
    statement = select(LoadOrder).order_by(LoadOrder.load_order_id.desc()).offset(offset).limit(limit)
    if actor.role.role_name != "ADMIN":
        statement = statement.where(LoadOrder.origin_agency_id == actor.agency_id)
    return [service.response(session, order) for order in session.scalars(statement)]


@router.get("/load-orders/{order_id}", response_model=OrderResponse, summary="Consultar detalle de carga")
def order(order_id: OrderId, session: DbSession, actor: Read):
    return service.response(session, service.scoped_order(session, actor, order_id))


@router.post("/load-orders", response_model=OrderResponse, status_code=201, summary="Crear orden de carga")
def create_order(payload: OrderCreate, session: DbSession, actor: Manage):
    require_operational_agency(session, actor)
    return service.create(session, actor, payload)


@router.post("/load-orders/{order_id}/shipments", response_model=OrderResponse, summary="Asociar paquete apto autorizado")
def associate(order_id: OrderId, payload: AssociateShipment, session: DbSession, actor: Manage):
    require_operational_agency(session, actor)
    return service.associate(session, actor, order_id, payload.shipment_id)


@router.put("/load-orders/{order_id}/training-placements", response_model=OrderResponse, summary="Validar correcciones de entrenamiento")
def train(order_id: OrderId, payload: TrainingInput, session: DbSession, actor: Train):
    require_operational_agency(session, actor)
    return service.revise(session, actor, order_id, payload)


@router.post("/load-orders/{order_id}/recommend",response_model=OrderResponse,summary="Generar recomendación aceptada validada")
def recommend(order_id: OrderId, payload: RevisionInput, session: DbSession, actor: Manage):
    from app.modules.ml.service import recommend as generate_recommendation
    require_operational_agency(session,actor)
    return generate_recommendation(session,actor,order_id,payload)


@router.post("/load-orders/{order_id}/actions/{action}", response_model=OrderResponse, summary="Actualizar ciclo de carga")
def transition(order_id: OrderId, action: Literal["confirm", "depart", "complete", "cancel"], payload: RevisionInput, session: DbSession, actor: Manage):
    require_operational_agency(session, actor)
    return service.transition(session, actor, order_id, action, payload)
