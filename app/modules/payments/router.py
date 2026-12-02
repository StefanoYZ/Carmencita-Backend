from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import DbSession
from app.core.errors import AuthError
from app.core.public_limits import enforce_public_limit
from app.modules.agencies.operations import require_operational_agency
from app.modules.identity.dependencies import require_permission
from app.modules.payments import service
from app.modules.payments.models import Payment
from app.modules.payments.provider import MercadoPagoProvider, get_payment_provider, verify_webhook_signature
from app.modules.payments.schemas import AgencyCollection, InternalPrepaidCreate, OnlinePaymentInput, PaymentContextResponse, PaymentLookup, PaymentOptionsResponse, PaymentResponse, PaymentStatusInput, PublicPaymentResponse, WebhookResponse
from app.modules.shipments.service import scoped_shipment
from app.modules.shipments.schemas import ShipmentResponse

router = APIRouter(tags=["Pagos"])
CollectPayments = Annotated[object, Depends(require_permission("PAYMENTS_CREATE"))]
ReadPayments = Annotated[object, Depends(require_permission("PAYMENTS_READ"))]
Provider = Annotated[MercadoPagoProvider, Depends(get_payment_provider)]


@router.get("/shipments/{shipment_id}/payments", response_model=list[PaymentResponse], summary="Consultar intentos de pago")
def list_payments(shipment_id: Annotated[int, Path(ge=1)], session: DbSession, actor: ReadPayments):
    scoped_shipment(session, actor, shipment_id)
    return [PaymentResponse.model_validate(payment) for payment in session.scalars(
        select(Payment).where(Payment.shipment_id == shipment_id).order_by(Payment.payment_id)
    )]


@router.post("/shipments/{shipment_id}/agency-payment", response_model=PaymentResponse, status_code=201, summary="Registrar cobro en agencia")
def agency_payment(shipment_id: Annotated[int, Path(ge=1)], payload: AgencyCollection, session: DbSession, actor: CollectPayments):
    require_operational_agency(session, actor)
    return service.collect_in_agency(session, actor, shipment_id, payload)


@router.post("/shipments/prepaid", response_model=ShipmentResponse, status_code=201, summary="Admitir envío con cobro", dependencies=[Depends(require_permission("SHIPMENTS_CREATE"))])
def prepaid_shipment(payload: InternalPrepaidCreate, session: DbSession, actor: CollectPayments):
    require_operational_agency(session, actor)
    return service.register_prepaid_internal(session, actor, payload)


async def online_quota(request: Request):
    settings = get_settings()
    await enforce_public_limit(request, "online-payments", limit=settings.public_payment_limit, window=settings.public_payment_window_seconds)


@router.post("/public/payments", response_model=PublicPaymentResponse, summary="Procesar intento online verificado", dependencies=[Depends(online_quota)])
async def online_payment(payload: OnlinePaymentInput, session: DbSession, provider: Provider):
    return await service.process_online(session, payload, provider)


@router.get("/public/payment-options", response_model=PaymentOptionsResponse, summary="Consultar disponibilidad de checkout")
def payment_options(provider: Provider):
    try:
        provider.require_configured()
        enabled = bool(provider.settings.mercadopago_public_key)
    except AuthError:
        enabled = False
    return PaymentOptionsResponse(enabled=enabled, public_key=provider.settings.mercadopago_public_key if enabled else None)


@router.post("/public/payment-context", response_model=PaymentContextResponse, summary="Verificar solicitud de cobro", dependencies=[Depends(online_quota)])
def payment_context(payload: PaymentLookup, session: DbSession):
    return service.payment_context(session, payload)


@router.post("/public/payment-status", response_model=PublicPaymentResponse, summary="Consultar resultado online autorizado", dependencies=[Depends(online_quota)])
async def payment_status(payload: PaymentStatusInput, session: DbSession, provider: Provider):
    return await service.refresh_public_payment(session, payload, provider)


@router.post("/payments/mercadopago/webhook", response_model=WebhookResponse, summary="Verificar notificación de pago")
async def payment_webhook(
    session: DbSession, provider: Provider,
    payment_id: Annotated[str, Query(alias="data.id", pattern=r"^[0-9]{1,50}$")],
    signature: Annotated[str, Header(alias="X-Signature", max_length=256)] = "",
    request_id: Annotated[str, Header(alias="X-Request-ID", max_length=100)] = "",
):
    verify_webhook_signature(signature, request_id, payment_id, get_settings())
    result = await provider.retrieve(payment_id)
    payment = session.scalar(select(Payment).where(
        Payment.request_key == result.merchant_reference, Payment.payment_channel == "ONLINE",
    ))
    if payment is not None:
        service.finalize_provider_result(session, payment.payment_id, result)
    return WebhookResponse()


@router.post("/payments/{payment_id}/reconcile", response_model=PaymentResponse, summary="Conciliar intento online pendiente")
async def reconcile_payment(payment_id: Annotated[int, Path(ge=1)], session: DbSession, actor: CollectPayments, provider: Provider):
    payment = session.get(Payment, payment_id)
    if payment is None:
        raise AuthError("RESOURCE_NOT_FOUND", "No se encontró el intento.", status_code=404)
    scoped_shipment(session, actor, payment.shipment_id)
    if payment.payment_status != "PENDING":
        return PaymentResponse.model_validate(payment)
    if payment.payment_channel != "ONLINE":
        raise AuthError("PAYMENT_RECONCILIATION_REQUIRED", "El intento no corresponde al proveedor online.", status_code=409)
    result = await (provider.retrieve(payment.external_reference) if payment.external_reference else provider.find_by_request(payment.request_key))
    updated, _ = service.finalize_provider_result(session, payment_id, result)
    return PaymentResponse.model_validate(updated)
