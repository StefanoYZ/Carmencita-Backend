from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AuthError
from app.core.security import hash_password
from app.modules.agencies.models import Agency
from app.modules.clients.models import Client
from app.modules.identity.models import InternalUser
from app.modules.payments.models import Payment
from app.modules.quotes import service as pricing
from app.modules.quotes.schemas import QuoteResponse
from app.modules.shipments.models import Shipment, ShipmentEvent, ShipmentPrice
from app.modules.shipments.schemas import (
    CancellationInput, InternalShipmentCreate, PreRegistrationResponse, PublicPreRegistration,
    ShipmentDetails, ShipmentResponse, ShipmentUpdate,
)

EXPIRY_DAYS = 15
MANUAL_CANCELLATION_DAYS = 3


def fail(message: str, status: int = 409):
    raise AuthError("RESOURCE_NOT_FOUND" if status == 404 else "SHIPMENT_CONFLICT", message, status_code=status)


def record_event(session: Session, shipment: Shipment, action: str, previous: str | None, actor: InternalUser | None = None):
    session.add(ShipmentEvent(
        shipment_id=shipment.shipment_id, action=action, from_status=previous,
        to_status=shipment.shipment_status, actor_user_id=actor.user_id if actor else None,
    ))


def require_origin(actor: InternalUser, agency_id: int):
    if actor.role.role_name != "ADMIN" and actor.agency_id != agency_id:
        fail("No se encontró el envío autorizado.", 404)


def scoped_shipment(session: Session, actor: InternalUser, shipment_id: int, *, writing: bool = False, lock: bool = False) -> Shipment:
    statement = select(Shipment).where(Shipment.shipment_id == shipment_id)
    if actor.role.role_name != "ADMIN":
        scope = Shipment.origin_agency_id == actor.agency_id
        if not writing:
            scope = or_(scope, Shipment.destination_agency_id == actor.agency_id)
        statement = statement.where(scope)
    if lock:
        statement = statement.with_for_update()
    shipment = session.scalar(statement)
    if shipment is None:
        fail("No se encontró el envío autorizado.", 404)
    return shipment


def agencies_active(session: Session, shipment: Shipment) -> bool:
    agencies = list(session.scalars(select(Agency).where(
        Agency.agency_id.in_((shipment.origin_agency_id, shipment.destination_agency_id)),
    )))
    return len(agencies) == 2 and all(agency.status == "ACTIVA" for agency in agencies)


def response(session: Session, shipment: Shipment) -> ShipmentResponse:
    derived = {"tariff_id", "subtotal", "igv", "total", "price_locked", "agencies_active"}
    data = {field: getattr(shipment, field) for field in ShipmentResponse.model_fields if field not in derived}
    return ShipmentResponse(
        **data, tariff_id=shipment.price.tariff_id, subtotal=shipment.price.subtotal,
        igv=shipment.price.igv, total=shipment.price.total, price_locked=shipment.price.is_locked,
        agencies_active=agencies_active(session, shipment),
    )


def public_response(shipment: Shipment) -> PreRegistrationResponse:
    return PreRegistrationResponse(
        pre_registration_code=shipment.pre_registration_code,
        expires_at=shipment.pre_registered_at + timedelta(days=EXPIRY_DAYS), total=shipment.price.total,
    )


def fingerprint(payload, *, exclude: set[str] | None = None) -> str:
    return hmac.new(
        get_settings().require_secure_secret_key().encode(),
        payload.model_dump_json(exclude={"request_key"} | (exclude or set())).encode(), hashlib.sha256,
    ).hexdigest()


def replay(session: Session, payload, digest: str) -> Shipment | None:
    previous = session.scalar(select(Shipment).where(Shipment.request_key == str(payload.request_key)))
    if previous and not hmac.compare_digest(previous.request_fingerprint, digest):
        fail("La clave de solicitud ya se utilizó con datos diferentes.")
    return previous


def set_price(shipment: Shipment, quote: QuoteResponse):
    if shipment.price is None:
        shipment.price = ShipmentPrice(is_locked=False)
    shipment.price.tariff_id = quote.tariff_id
    shipment.price.subtotal = quote.subtotal
    shipment.price.igv = quote.igv
    shipment.price.total = quote.total


def _clients(session: Session, sender_id: int, receiver_id: int) -> tuple[Client, Client]:
    sender, receiver = session.get(Client, sender_id), session.get(Client, receiver_id)
    if sender is None or receiver is None:
        fail("Registra remitente y destinatario antes de crear el envío.", 422)
    return sender, receiver


def _public_clients(session: Session, payload: PublicPreRegistration) -> tuple[Client, Client]:
    people = {(person.document_type, person.document_number): person for person in (payload.receiver, payload.sender)}
    resolved = {}
    # Stable ordering avoids opposite-sender/receiver insert deadlocks.
    for key, person in sorted(people.items()):
        existing = session.scalar(select(Client).where(Client.document_type == key[0], Client.document_number == key[1]))
        if existing is None:
            try:
                with session.begin_nested():
                    existing = Client(**person.model_dump())
                    session.add(existing)
                    session.flush()
            except IntegrityError:
                existing = session.scalar(select(Client).where(Client.document_type == key[0], Client.document_number == key[1]))
                if existing is None:
                    raise
        # Never let an anonymous registration overwrite an existing master contact.
        resolved[key] = existing
    return (
        resolved[(payload.sender.document_type, payload.sender.document_number)],
        resolved[(payload.receiver.document_type, payload.receiver.document_number)],
    )


def _finish_create(session: Session, shipment: Shipment, payload, digest: str) -> Shipment:
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        previous = replay(session, payload, digest)
        if previous is not None:
            return previous
        fail("El envío entró en conflicto con otra solicitud; no se guardó parcialmente.")
    session.refresh(shipment)
    return shipment


def build_internal_shipment(session: Session, actor: InternalUser, payload, digest: str, *, collection_mode: str) -> Shipment:
    """Build within the caller's transaction; origin-prepaid callers must also record collection."""
    require_origin(actor, payload.origin_agency_id)
    pricing.validate_route(session, payload, lock=True)
    quote = pricing.quote(session, payload.quote_input())
    sender, receiver = _clients(session, payload.sender_client_id, payload.receiver_client_id)
    now = datetime.now(UTC)
    shipment = Shipment(
        **payload.model_dump(include=set(ShipmentDetails.model_fields)),
        request_key=str(payload.request_key), request_fingerprint=digest,
        collection_mode=collection_mode, sender_client_id=sender.client_id, receiver_client_id=receiver.client_id,
        sender_phone=sender.phone, receiver_phone=receiver.phone, security_password=hash_password(payload.delivery_pin),
        shipment_status="REGISTRADA", register_channel="INTERNO", registered_at=now, updated_at=now,
    )
    set_price(shipment, quote)
    session.add(shipment)
    session.flush()
    return shipment


def register_cash_on_delivery(session: Session, actor: InternalUser, payload: InternalShipmentCreate) -> ShipmentResponse:
    require_origin(actor, payload.origin_agency_id)
    digest = fingerprint(payload)
    previous = replay(session, payload, digest)
    if previous:
        return response(session, previous)
    try:
        shipment = build_internal_shipment(session, actor, payload, digest, collection_mode="DESTINATION")
        record_event(session, shipment, "ADMITTED_COD", None, actor)
    except IntegrityError:
        session.rollback()
        previous = replay(session, payload, digest)
        if previous is not None:
            return response(session, previous)
        fail("No se pudo registrar el envío.")
    return response(session, _finish_create(session, shipment, payload, digest))


def preregister(session: Session, payload: PublicPreRegistration) -> PreRegistrationResponse:
    digest = fingerprint(payload)
    previous = replay(session, payload, digest)
    if previous:
        return public_response(previous)
    pricing.validate_route(session, payload, lock=True)
    quote = pricing.quote(session, payload.quote_input())
    sender, receiver = _public_clients(session, payload)
    now = datetime.now(UTC)
    shipment = Shipment(
        **payload.model_dump(include=set(ShipmentDetails.model_fields)),
        request_key=str(payload.request_key), request_fingerprint=digest,
        collection_mode=payload.collection_mode, sender_client_id=sender.client_id, receiver_client_id=receiver.client_id,
        sender_phone=payload.sender.phone, receiver_phone=payload.receiver.phone,
        security_password=hash_password(payload.delivery_pin), shipment_status="PRE_REGISTRADA", register_channel="EXTERNO",
        pre_registration_code="P" + secrets.token_hex(7).upper(), pre_registered_at=now, updated_at=now,
        privacy_notice_version=payload.privacy_notice_version, privacy_accepted_at=now,
    )
    set_price(shipment, quote)
    session.add(shipment)
    try:
        session.flush()
        record_event(session, shipment, "PRE_REGISTERED", None)
    except IntegrityError:
        session.rollback()
        previous = replay(session, payload, digest)
        if previous:
            return public_response(previous)
        fail("No se pudo crear el pre-registro.")
    return public_response(_finish_create(session, shipment, payload, digest))


def expire_one(session: Session, shipment: Shipment, now: datetime) -> bool:
    if shipment.shipment_status != "PRE_REGISTRADA" or shipment.price.is_locked or shipment.pre_registered_at + timedelta(days=EXPIRY_DAYS) > now:
        return False
    if session.scalar(select(Payment.payment_id).where(Payment.shipment_id == shipment.shipment_id, Payment.payment_status == "PENDING").limit(1)):
        return False
    previous = shipment.shipment_status
    shipment.shipment_status = "ANULADA"
    shipment.cancellation_reason_code = "PRE_REGISTRO_VENCIDO"
    shipment.canceled_at = now
    shipment.updated_at = now
    record_event(session, shipment, "EXPIRED", previous)
    return True


def get_shipment(session: Session, actor: InternalUser, shipment_id: int) -> ShipmentResponse:
    shipment = scoped_shipment(session, actor, shipment_id, lock=True)
    if expire_one(session, shipment, datetime.now(UTC)):
        session.commit()
    return response(session, shipment)


def update_shipment(session: Session, actor: InternalUser, shipment_id: int, payload: ShipmentUpdate) -> ShipmentResponse:
    shipment = scoped_shipment(session, actor, shipment_id, writing=True, lock=True)
    if expire_one(session, shipment, datetime.now(UTC)):
        session.commit()
        fail("El pre-registro venció.")
    if shipment.shipment_status not in {"PRE_REGISTRADA", "REGISTRADA"} or shipment.price.is_locked:
        fail("El estado o pago del envío ya no permite corregir sus datos.")
    assert_no_pending_payments(session, shipment)
    require_origin(actor, payload.origin_agency_id)
    pricing.validate_route(session, payload, lock=True)
    quote = pricing.quote(session, payload.quote_input())
    sender, receiver = _clients(session, payload.sender_client_id, payload.receiver_client_id)
    for key, value in payload.model_dump().items():
        setattr(shipment, key, value)
    shipment.sender_phone, shipment.receiver_phone = sender.phone, receiver.phone
    shipment.updated_at = datetime.now(UTC)
    set_price(shipment, quote)
    record_event(session, shipment, "CORRECTED", shipment.shipment_status, actor)
    session.commit()
    return response(session, shipment)


def admit_pre_registration(session: Session, actor: InternalUser, shipment_id: int) -> ShipmentResponse:
    shipment = scoped_shipment(session, actor, shipment_id, writing=True, lock=True)
    now = datetime.now(UTC)
    if expire_one(session, shipment, now):
        session.commit()
        fail("El pre-registro venció.")
    if shipment.shipment_status != "PRE_REGISTRADA":
        fail("El envío ya no es un pre-registro pendiente.")
    # Origin-prepaid admission is completed atomically by the payments module.
    if shipment.collection_mode != "DESTINATION" and not shipment.price.is_locked:
        fail("La modalidad de pago en origen requiere completar el cobro antes de admitir.")
    pricing.validate_route(session, shipment, lock=True)
    shipment.shipment_status = "REGISTRADA"
    shipment.registered_at = now
    shipment.updated_at = now
    record_event(session, shipment, "ADMITTED", "PRE_REGISTRADA", actor)
    session.commit()
    return response(session, shipment)


def cancel_pre_registration(session: Session, actor: InternalUser, shipment_id: int, payload: CancellationInput) -> ShipmentResponse:
    shipment = scoped_shipment(session, actor, shipment_id, writing=True, lock=True)
    now = datetime.now(UTC)
    if expire_one(session, shipment, now):
        session.commit()
        return response(session, shipment)
    if shipment.shipment_status != "PRE_REGISTRADA" or shipment.price.is_locked:
        fail("Solo se puede anular un pre-registro pendiente sin pago aprobado.")
    assert_no_pending_payments(session, shipment)
    if payload.reason_code == "ANULADO_SECRETARIA":
        if shipment.pre_registered_at + timedelta(days=MANUAL_CANCELLATION_DAYS) >= now:
            fail("La anulación manual requiere más de tres días desde el pre-registro.")
    elif not payload.customer_declines_agency_change or agencies_active(session, shipment):
        fail("La anulación inmediata requiere una agencia inactiva y rechazo del cambio por el cliente.")
    shipment.shipment_status = "ANULADA"
    shipment.cancellation_reason_code = payload.reason_code
    shipment.canceled_at = now
    shipment.updated_at = now
    record_event(session, shipment, "CANCELED", "PRE_REGISTRADA", actor)
    session.commit()
    return response(session, shipment)


def assert_no_pending_payments(session: Session, shipment: Shipment) -> None:
    pending = session.scalar(select(Payment.payment_id).where(
        Payment.shipment_id == shipment.shipment_id, Payment.payment_status == "PENDING",
    ).limit(1))
    if pending:
        fail("Hay un intento de pago pendiente de conciliación; no se puede modificar ni anular.")


def expire_pending(session: Session) -> int:
    now = datetime.now(UTC)
    pending = list(session.scalars(select(Shipment).where(
        Shipment.shipment_status == "PRE_REGISTRADA",
        Shipment.pre_registered_at <= now - timedelta(days=EXPIRY_DAYS),
    ).with_for_update(skip_locked=True)))
    total = sum(expire_one(session, shipment, now) for shipment in pending)
    session.commit()
    return total
