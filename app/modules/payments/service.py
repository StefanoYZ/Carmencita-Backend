from datetime import UTC, datetime
import hmac

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AuthError
from app.modules.clients.models import Client
from app.modules.identity.models import InternalUser
from app.modules.payments.models import Payment
from app.modules.payments.provider import MercadoPagoProvider, ProviderResult
from app.modules.payments.schemas import AgencyCollection, InternalPrepaidCreate, OnlinePaymentInput, PaymentContextResponse, PaymentLookup, PaymentResponse, PaymentStatusInput, PublicPaymentResponse
from app.modules.quotes import service as pricing
from app.modules.shipments import service as shipping
from app.modules.shipments.models import Shipment
from app.modules.shipments.schemas import ShipmentResponse


def conflict(message: str):
    raise AuthError("PAYMENT_CONFLICT", message, status_code=409)


def _existing(session: Session, request_key: str, digest: str, shipment_id: int) -> Payment | None:
    payment = session.scalar(select(Payment).where(Payment.request_key == request_key))
    if payment and (payment.shipment_id != shipment_id or not hmac.compare_digest(payment.request_fingerprint, digest)):
        conflict("La clave del intento ya se utilizó con datos diferentes.")
    return payment


def _ensure_unpaid(session: Session, shipment: Shipment):
    if shipment.price.is_locked or session.scalar(select(Payment.payment_id).where(
        Payment.shipment_id == shipment.shipment_id, Payment.payment_status == "APPROVED",
    ).limit(1)):
        conflict("El envío ya tiene un pago aprobado.")
    shipping.assert_no_pending_payments(session, shipment)


def _approve_shipment(session: Session, shipment: Shipment, actor: InternalUser | None = None):
    shipment.price.is_locked = True
    previous = shipment.shipment_status
    if previous == "PRE_REGISTRADA":
        shipment.shipment_status = "REGISTRADA"
        shipment.registered_at = datetime.now(UTC)
        shipment.updated_at = datetime.now(UTC)
    shipping.record_event(session, shipment, "PAYMENT_APPROVED", previous, actor)


def _agency_payment(session: Session, shipment: Shipment, actor: InternalUser, payload: AgencyCollection) -> Payment:
    _ensure_unpaid(session, shipment)
    now = datetime.now(UTC)
    payment = Payment(
        shipment_id=shipment.shipment_id, request_key=str(payload.request_key),
        request_fingerprint=shipping.fingerprint(payload), payment_channel="AGENCY",
        payment_method=payload.payment_method,
        payer_client_id=shipment.receiver_client_id if shipment.collection_mode == "DESTINATION" else shipment.sender_client_id,
        payment_provider={"CASH": None, "CARD": "AGENCY_TERMINAL", "YAPE": "AGENCY_YAPE"}[payload.payment_method],
        external_reference=payload.external_reference, amount=shipment.price.total, payment_status="APPROVED",
        result_code="agency_collection_recorded", recorded_by_user_id=actor.user_id,
        started_at=now, completed_at=now, created_at=now, updated_at=now,
    )
    session.add(payment)
    session.flush()
    _approve_shipment(session, shipment, actor)
    return payment


def collect_in_agency(session: Session, actor: InternalUser, shipment_id: int, payload: AgencyCollection) -> PaymentResponse:
    shipment = shipping.scoped_shipment(session, actor, shipment_id, lock=True)
    previous = _existing(session, str(payload.request_key), shipping.fingerprint(payload), shipment_id)
    if previous:
        return PaymentResponse.model_validate(previous)
    if shipping.expire_one(session, shipment, datetime.now(UTC)):
        session.commit()
        conflict("El pre-registro venció; no se registró un cobro.")
    if shipment.collection_mode == "DESTINATION":
        required_agency = shipment.destination_agency_id
        if shipment.shipment_status != "EN_DESTINO":
            conflict("La contraentrega se cobra cuando el envío está en destino.")
    else:
        required_agency = shipment.origin_agency_id
        if shipment.shipment_status != "PRE_REGISTRADA":
            conflict("El cobro de origen requiere un pre-registro pendiente.")
    shipping.require_origin(actor, required_agency)
    pricing.validate_route(session, shipment, lock=True)
    try:
        payment = _agency_payment(session, shipment, actor, payload)
        session.commit()
    except IntegrityError:
        session.rollback()
        previous = _existing(session, str(payload.request_key), shipping.fingerprint(payload), shipment_id)
        if previous:
            return PaymentResponse.model_validate(previous)
        conflict("El cobro o su referencia ya están registrados; no se duplicó el pago.")
    return PaymentResponse.model_validate(payment)


def register_prepaid_internal(session: Session, actor: InternalUser, payload: InternalPrepaidCreate) -> ShipmentResponse:
    shipping.require_origin(actor, payload.origin_agency_id)
    digest = shipping.fingerprint(payload)
    previous = shipping.replay(session, payload, digest)
    if previous:
        return shipping.response(session, previous)
    try:
        shipment = shipping.build_internal_shipment(session, actor, payload, digest, collection_mode="ORIGIN")
        shipping.record_event(session, shipment, "ADMITTED_PREPAID", None, actor)
        _agency_payment(session, shipment, actor, payload.payment)
        session.commit()
    except IntegrityError:
        session.rollback()
        previous = shipping.replay(session, payload, digest)
        if previous:
            return shipping.response(session, previous)
        conflict("La referencia o solicitud ya se utilizó; no se creó un envío parcial.")
    return shipping.response(session, shipment)


def _public_shipment(session: Session, payload: PaymentLookup) -> Shipment:
    shipment = session.scalar(select(Shipment).where(
        Shipment.pre_registration_code == payload.pre_registration_code,
    ).with_for_update())
    person = session.get(Client, shipment.sender_client_id) if shipment else None
    if person is None or person.document_type != payload.sender_document.document_type or not hmac.compare_digest(person.document_number, payload.sender_document.document_number):
        raise AuthError("RESOURCE_NOT_FOUND", "No se encontró una solicitud de pago autorizada.", status_code=404)
    return shipment


def payment_context(session: Session, payload: PaymentLookup) -> PaymentContextResponse:
    shipment = _public_shipment(session, payload)
    if shipping.expire_one(session, shipment, datetime.now(UTC)):
        session.commit()
    pending = session.scalar(select(Payment.request_key).where(
        Payment.shipment_id == shipment.shipment_id, Payment.payment_status == "PENDING",
    ))
    return PaymentContextResponse(
        amount=shipment.price.total,
        can_pay=shipment.collection_mode == "ORIGIN" and shipment.shipment_status == "PRE_REGISTRADA" and not shipment.price.is_locked and pending is None,
        pending_request_key=pending,
    )


def public_response(payment: Payment, shipment: Shipment) -> PublicPaymentResponse:
    return PublicPaymentResponse(
        request_key=payment.request_key, payment_status=payment.payment_status,
        amount=payment.amount, shipment_code=shipment.shipment_code,
    )


def finalize_provider_result(session: Session, payment_id: int, result: ProviderResult) -> tuple[Payment, Shipment]:
    initial = session.get(Payment, payment_id)
    if initial is None:
        raise AuthError("RESOURCE_NOT_FOUND", "No se encontró el intento de pago.", status_code=404)
    shipment = session.scalar(select(Shipment).where(Shipment.shipment_id == initial.shipment_id).with_for_update())
    payment = session.scalar(select(Payment).where(Payment.payment_id == payment_id).with_for_update().execution_options(populate_existing=True))
    if result.merchant_reference != payment.request_key or result.amount != payment.amount or result.method != payment.provider_method_id:
        raise AuthError("PAYMENT_PROVIDER_MISMATCH", "El resultado no coincide con el intento, importe o medio esperado.", status_code=502)
    if payment.external_reference and payment.external_reference != result.external_reference:
        raise AuthError("PAYMENT_PROVIDER_MISMATCH", "La referencia del proveedor no coincide con el intento.", status_code=502)
    if payment.payment_status != "PENDING":
        # Duplicate or out-of-order notifications never undo an authoritative terminal outcome.
        return payment, shipment
    payment.external_reference = result.external_reference
    payment.payment_status = result.status
    payment.result_code = result.result_code
    payment.updated_at = datetime.now(UTC)
    if result.status != "PENDING":
        payment.completed_at = datetime.now(UTC)
    if result.status == "APPROVED":
        _approve_shipment(session, shipment)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        conflict("El resultado entra en conflicto con otro pago; requiere conciliación.")
    return payment, shipment


async def process_online(session: Session, payload: OnlinePaymentInput, provider: MercadoPagoProvider) -> PublicPaymentResponse:
    provider.require_configured()
    shipment = _public_shipment(session, payload)
    digest = shipping.fingerprint(payload, exclude={"provider_token"})
    existing = _existing(session, str(payload.request_key), digest, shipment.shipment_id)
    if existing is not None and existing.payment_status != "PENDING":
        return public_response(existing, shipment)
    if existing is None:
        if shipping.expire_one(session, shipment, datetime.now(UTC)):
            session.commit()
            conflict("El pre-registro venció.")
        if shipment.collection_mode != "ORIGIN" or shipment.shipment_status != "PRE_REGISTRADA":
            conflict("El pago online corresponde al remitente de un pre-registro con cobro en origen.")
        pricing.validate_route(session, shipment, lock=True)
        _ensure_unpaid(session, shipment)
        existing = Payment(
            shipment_id=shipment.shipment_id, request_key=str(payload.request_key), request_fingerprint=digest,
            payment_channel="ONLINE", payment_method=payload.payment_method, payer_client_id=shipment.sender_client_id,
            payment_provider="MERCADOPAGO", provider_method_id=payload.payment_method_id,
            amount=shipment.price.total, payment_status="PENDING",
        )
        session.add(existing)
        session.flush()
    payment_id, amount, external_reference = existing.payment_id, existing.amount, existing.external_reference
    # Persist the attempt before network I/O. A timeout cannot erase a potentially real charge.
    session.commit()
    result = await (provider.retrieve(external_reference) if external_reference else provider.create(payload, amount))
    payment, shipment = finalize_provider_result(session, payment_id, result)
    return public_response(payment, shipment)


async def refresh_public_payment(session: Session, payload: PaymentStatusInput, provider: MercadoPagoProvider) -> PublicPaymentResponse:
    shipment = _public_shipment(session, payload)
    payment = session.scalar(select(Payment).where(
        Payment.shipment_id == shipment.shipment_id, Payment.request_key == str(payload.request_key), Payment.payment_channel == "ONLINE",
    ))
    if payment is None:
        raise AuthError("RESOURCE_NOT_FOUND", "No se encontró una solicitud de pago autorizada.", status_code=404)
    if payment.payment_status != "PENDING":
        return public_response(payment, shipment)
    payment_id, reference, request_key = payment.payment_id, payment.external_reference, payment.request_key
    session.commit()
    result = await (provider.retrieve(reference) if reference else provider.find_by_request(request_key))
    payment, shipment = finalize_provider_result(session, payment_id, result)
    return public_response(payment, shipment)
