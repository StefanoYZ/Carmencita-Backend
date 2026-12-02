from datetime import UTC, datetime
from decimal import Decimal as D
import hmac
import secrets
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from app.core.errors import AuthError
from app.modules.agencies.models import Agency
from app.modules.identity.models import InternalUser
from app.modules.loading.models import LoadDetail, LoadOrder, Placement, Truck
from app.modules.loading.schemas import LoadPackage, OrderResponse, PlacementResponse, TruckResponse
from app.modules.loading import physics
from app.modules.payments.models import Payment
from app.modules.shipments import service as shipping
from app.modules.shipments.models import Shipment


def conflict(message):
    raise AuthError("LOAD_CONFLICT", message, status_code=409)


def scoped_order(session, actor, oid, *, lock=False):
    statement = select(LoadOrder).where(LoadOrder.load_order_id == oid)
    if actor.role.role_name != "ADMIN":
        statement = statement.where(LoadOrder.origin_agency_id == actor.agency_id)
    if lock:
        statement = statement.with_for_update()
    order = session.scalar(statement)
    if order is None:
        raise AuthError("RESOURCE_NOT_FOUND", "No se encontró la orden autorizada.", status_code=404)
    return order


def packages(session, order):
    return list(session.scalars(select(Shipment).join(LoadDetail, LoadDetail.shipment_id == Shipment.shipment_id)
                               .where(LoadDetail.load_order_id == order.load_order_id).order_by(LoadDetail.load_sequence)))


def placements(session, order):
    return list(session.scalars(select(Placement).where(
        Placement.load_order_id == order.load_order_id, Placement.revision == order.current_revision,
        Placement.placement_status.in_(("VALIDATED", "SELECTED")),
    ).order_by(Placement.shipment_id)))


def response(session, order):
    truck = session.get(Truck, order.truck_id)
    cargo, positions = packages(session, order), placements(session, order)
    volume = sum((p.oriented_length_cm * p.oriented_width_cm * p.oriented_height_cm for p in positions), D(0))
    return OrderResponse(
        **{field: getattr(order, field) for field in OrderResponse.model_fields if field not in {"truck", "packages", "placements", "total_weight_kg", "volume_utilization"}},
        truck=TruckResponse.model_validate(truck), packages=[LoadPackage.model_validate(p) for p in cargo],
        placements=[PlacementResponse.model_validate(p) for p in positions],
        total_weight_kg=sum((p.weight_kg for p in cargo), D(0)),
        volume_utilization=(volume / (truck.length_cm * truck.width_cm * truck.height_cm)).quantize(D(".000001")),
    )


def operational_resources(session, order):
    truck = session.scalar(select(Truck).where(Truck.truck_id == order.truck_id).with_for_update())
    driver = session.scalar(select(InternalUser).where(InternalUser.user_id == order.driver_user_id).with_for_update())
    agency = session.get(Agency, order.origin_agency_id)
    if truck is None or truck.status != "ACTIVO" or driver is None or not driver.is_active or (
        driver.role is None or driver.role.role_name != "DRIVER" or driver.agency_id != order.origin_agency_id
    ) or agency is None or agency.status != "ACTIVA":
        conflict("La orden requiere vehículo activo, agencia activa y conductor DRIVER activo de la misma agencia.")
    return truck


def create(session, actor, payload):
    shipping.require_origin(actor, payload.origin_agency_id)
    digest = shipping.fingerprint(payload)
    old = session.scalar(select(LoadOrder).where(LoadOrder.request_key == str(payload.request_key)))
    if old:
        if not hmac.compare_digest(old.request_fingerprint, digest):
            conflict("La clave de solicitud ya se utilizó con otra orden.")
        return response(session, old)
    if payload.flow_mode == "RECOMMENDATION":
        raise AuthError("MODEL_NOT_ACCEPTED", "No existe un modelo validado para recomendación operativa.", status_code=409)
    order = LoadOrder(**payload.model_dump(exclude={"request_key"}), request_key=str(payload.request_key),
                      request_fingerprint=digest, load_order_code="OC" + secrets.token_hex(8).upper(), status="PLANNED", current_revision=0)
    operational_resources(session, order)
    try:
        session.add(order)
        session.commit()
    except IntegrityError:
        session.rollback()
        old = session.scalar(select(LoadOrder).where(LoadOrder.request_key == str(payload.request_key)))
        if old and hmac.compare_digest(old.request_fingerprint, digest):
            return response(session, old)
        conflict("Vehículo o conductor ya asignado a una orden activa, o solicitud duplicada.")
    return response(session, order)


def associate(session, actor, oid, sid):
    order = scoped_order(session, actor, oid, lock=True)
    if order.status != "PLANNED":
        conflict("Solo se asocian paquetes a una orden planificada.")
    truck = operational_resources(session, order)
    shipment = shipping.scoped_shipment(session, actor, sid, writing=True, lock=True)
    if session.get(LoadDetail, (oid, sid)):
        return response(session, order)
    cargo = packages(session, order)
    if len(cargo) >= 100:
        conflict("La simulación admite como máximo 100 paquetes por orden.")
    if shipment.shipment_status != "REGISTRADA" or shipment.origin_agency_id != order.origin_agency_id or not shipping.agencies_active(session, shipment):
        conflict("El paquete no está admitido en la agencia de origen o su ruta no está operativa.")
    if shipment.collection_mode != "DESTINATION" and not session.scalar(select(Payment.payment_id).where(
        Payment.shipment_id == sid, Payment.payment_status == "APPROVED",
    )):
        conflict("El envío con cobro en origen requiere pago aprobado.")
    if sum((p.weight_kg for p in cargo), shipment.weight_kg) > truck.load_capacity_kg:
        conflict("La carga excede el peso del vehículo.")
    possible = False
    from types import SimpleNamespace
    for code in physics.ORIENTATIONS:
        try:
            box = physics.make_box(shipment, SimpleNamespace(orientation_code=code, position_x_cm=D(0), position_y_cm=D(0), position_z_cm=D(0)))
            if box.length <= truck.length_cm and box.width <= truck.width_cm and box.height <= truck.height_cm:
                possible = True
        except ValueError:
            pass
    if not possible:
        conflict("El paquete no cabe en el vehículo con la cara base declarada.")
    session.add(LoadDetail(load_order_id=oid, shipment_id=sid, load_sequence=len(cargo) + 1))
    shipment.shipment_status, shipment.preparation_at = "EN_PREPARACION", datetime.now(UTC)
    shipment.updated_at = datetime.now(UTC)
    shipping.record_event(session, shipment, "LOAD_ASSOCIATED", "REGISTRADA", actor)
    # Adding a package invalidates an earlier complete plan without deleting its history.
    order.current_revision = 0
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        conflict("El paquete ya pertenece a otra carga o cambió durante la operación.")
    return response(session, order)


def revise(session, actor, oid, payload):
    order = scoped_order(session, actor, oid, lock=True)
    if order.status != "PLANNED" or order.flow_mode != "TRAINING":
        conflict("Solo se editan posiciones en entrenamiento planificado, nunca en recomendación operativa.")
    if payload.expected_revision != order.current_revision:
        conflict("La revisión cambió; consulta la orden antes de corregir.")
    cargo = {s.shipment_id: s for s in packages(session, order)}
    if set(cargo) != {p.shipment_id for p in payload.placements} or len(cargo) != len(payload.placements):
        conflict("El acomodo debe incluir exactamente una posición por paquete de la orden.")
    truck = operational_resources(session, order)
    errors, boxes = [], []
    for p in payload.placements:
        try:
            boxes.append(physics.make_box(cargo[p.shipment_id], p))
        except ValueError as error:
            errors.append(f"Paquete {p.shipment_id}: {error}")
            boxes.append(physics.make_box(cargo[p.shipment_id], p, enforce_base=False))
    errors.extend(physics.validate(truck, boxes))
    revision = (session.scalar(select(func.max(Placement.revision)).where(Placement.load_order_id == oid)) or 0) + 1
    for box in boxes:
        session.add(Placement(
            load_order_id=oid, shipment_id=box.shipment_id, revision=revision, placement_source="HUMAN_CORRECTION",
            placement_status="REJECTED" if errors else "VALIDATED", position_x_cm=box.x, position_y_cm=box.y, position_z_cm=box.z,
            oriented_length_cm=box.length, oriented_width_cm=box.width, oriented_height_cm=box.height,
            orientation_code=box.orientation_code, correction_context=payload.correction_context, created_by_user_id=actor.user_id,
        ))
    if not errors:
        order.current_revision = revision
    session.commit()
    if errors:
        raise AuthError("PHYSICAL_CONSTRAINT", "Acomodo rechazado: " + " ".join(errors[:5]), details=errors, status_code=422)
    return response(session, order)


def transition(session, actor, oid, action, payload):
    order = scoped_order(session, actor, oid, lock=True)
    if payload.expected_revision != order.current_revision:
        conflict("La revisión cambió; consulta la orden.")
    expected, target = {"confirm": ("PLANNED", "LOADING"), "depart": ("LOADING", "DEPARTED"),
                        "complete": ("DEPARTED", "COMPLETED"), "cancel": ("PLANNED", "CANCELED")}[action]
    if order.status == target:
        return response(session, order)
    if order.status != expected:
        conflict("La transición de la orden no está permitida.")
    cargo = packages(session, order)
    if action == "cancel":
        if cargo:
            conflict("Una orden con carga requiere un procedimiento de descarga autorizado; no se cancela automáticamente.")
    elif action == "complete":
        if any(s.shipment_status not in {"EN_DESTINO", "ENTREGADA"} for s in cargo):
            conflict("Recibe todos los envíos en sus destinos antes de completar el viaje.")
        order.arrived_at = datetime.now(UTC)
    else:
        truck = operational_resources(session, order)
        plan = placements(session, order)
        if not cargo or len(plan) != len(cargo):
            conflict("Valida un acomodo completo antes de confirmar o salir.")
        by_id = {s.shipment_id: s for s in cargo}
        boxes = [physics.make_box(by_id[p.shipment_id], p) for p in plan]
        errors = physics.validate(truck, boxes)
        if errors:
            conflict("El acomodo dejó de ser válido; revisa la carga.")
        if action == "confirm":
            revision = (session.scalar(select(func.max(Placement.revision)).where(Placement.load_order_id == oid)) or 0) + 1
            for p in plan:
                session.add(Placement(
                    load_order_id=oid, shipment_id=p.shipment_id, revision=revision,
                    placement_status="SELECTED", placement_source="OPERATIONAL_FINAL",
                    **{field: getattr(p, field) for field in ("position_x_cm", "position_y_cm", "position_z_cm",
                       "oriented_length_cm", "oriented_width_cm", "oriented_height_cm", "orientation_code", "model_version")},
                    correction_context="Selección del acomodo validado.", created_by_user_id=actor.user_id,
                ))
            order.current_revision = revision
        else:
            for sid in sorted(by_id):
                shipment = shipping.scoped_shipment(session, actor, sid, writing=True, lock=True)
                if shipment.shipment_status != "EN_PREPARACION" or not shipping.agencies_active(session, shipment):
                    conflict("La salida requiere paquetes en preparación y agencias operativas.")
                shipment.shipment_status = "EN_TRANSITO"
                shipment.in_transit_at = shipment.updated_at = datetime.now(UTC)
                shipping.record_event(session, shipment, "DEPARTED", "EN_PREPARACION", actor)
            order.departed_at = datetime.now(UTC)
    order.status, order.updated_at = target, datetime.now(UTC)
    session.commit()
    return response(session, order)
