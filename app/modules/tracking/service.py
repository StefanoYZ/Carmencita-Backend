from datetime import UTC, datetime
import hmac
from io import BytesIO
import re
from sqlalchemy import select
from app.core.errors import AuthError
from app.core.security import verify_password
from app.modules.agencies.models import Agency
from app.modules.clients.models import Client
from app.modules.payments.models import Payment
from app.modules.shipments import service as shipping
from app.modules.shipments.models import Shipment
from app.modules.tracking.models import Delivery
from app.modules.tracking.schemas import DeliveryResponse, PublicTracking


def destination_shipment(session, actor, shipment_id):
    shipment = shipping.scoped_shipment(session, actor, shipment_id, lock=True)
    if actor.role.role_name != "ADMIN" and actor.agency_id != shipment.destination_agency_id:
        shipping.fail("No se encontró el envío autorizado.", 404)
    return shipment


def public_tracking(session, code):
    shipment = session.scalar(select(Shipment).where(
        Shipment.shipment_code == code, Shipment.shipment_status.not_in(("PRE_REGISTRADA", "ANULADA")),
    ))
    if shipment is None:
        shipping.fail("No se encontró el envío.", 404)
    return PublicTracking(
        shipment_code=shipment.shipment_code, origin=session.get(Agency, shipment.origin_agency_id).district,
        destination=session.get(Agency, shipment.destination_agency_id).district,
        shipment_status=shipment.shipment_status, receiver_name=session.get(Client, shipment.receiver_client_id).full_name,
    )


def arrive(session, actor, shipment_id):
    shipment = destination_shipment(session, actor, shipment_id)
    if shipment.shipment_status == "EN_DESTINO":
        return shipping.response(session, shipment)
    if shipment.shipment_status != "EN_TRANSITO":
        shipping.fail("Solo un envío en tránsito puede recibirse en destino.")
    shipment.shipment_status = "EN_DESTINO"
    shipment.at_destination_at = shipment.updated_at = datetime.now(UTC)
    shipping.record_event(session, shipment, "ARRIVED", "EN_TRANSITO", actor)
    session.commit()
    return shipping.response(session, shipment)


def confirm_delivery(session, actor, shipment_id, payload):
    shipment = destination_shipment(session, actor, shipment_id)
    # Validate the code/PIN before either creating or replaying delivery evidence.
    if not hmac.compare_digest(shipment.shipment_code or "", payload.shipment_code) or not verify_password(payload.delivery_pin, shipment.security_password):
        raise AuthError("DELIVERY_VALIDATION_FAILED", "Los datos de validación no coinciden.", status_code=422)
    digits = lambda value: re.sub(r"[^0-9]", "", value)
    existing = session.scalar(select(Delivery).where(Delivery.shipment_id == shipment_id))
    if existing:
        if existing.receiver_document_number != payload.receiver_dni or digits(existing.receiver_phone) != digits(payload.phone):
            shipping.fail("La entrega ya fue registrada con otro receptor.")
        return DeliveryResponse.model_validate(existing)
    receiver = session.get(Client, shipment.receiver_client_id)
    is_recipient = receiver.document_type == "DNI" and hmac.compare_digest(receiver.document_number, payload.receiver_dni)
    if is_recipient and not hmac.compare_digest(digits(shipment.receiver_phone), digits(payload.phone)):
        raise AuthError("DELIVERY_VALIDATION_FAILED", "Los datos de validación no coinciden.", status_code=422)
    if shipment.shipment_status != "EN_DESTINO":
        shipping.fail("Solo se entrega un envío recibido en la agencia de destino.")
    if not session.scalar(select(Payment.payment_id).where(Payment.shipment_id == shipment_id, Payment.payment_status == "APPROVED")):
        shipping.fail("Registra el cobro aprobado antes de entregar la encomienda.")
    now = datetime.now(UTC)
    delivery = Delivery(
        shipment_id=shipment_id, receiver_type="DESTINATARIO" if is_recipient else "TERCERO_AUTORIZADO",
        receiver_document_type="DNI", receiver_document_number=payload.receiver_dni,
        receiver_name=receiver.full_name if is_recipient else payload.full_name,
        receiver_phone=shipment.receiver_phone if is_recipient else payload.phone,
        delivered_at=now, validated_by_user_id=actor.user_id,
    )
    session.add(delivery)
    session.flush()
    shipment.shipment_status = "ENTREGADA"
    shipment.updated_at = now
    shipping.record_event(session, shipment, "DELIVERED", "EN_DESTINO", actor)
    session.commit()
    return DeliveryResponse.model_validate(delivery)


def qr_label(session, actor, shipment_id):
    import qrcode
    from qrcode.image.svg import SvgPathImage
    shipment = shipping.scoped_shipment(session, actor, shipment_id)
    if not shipment.shipment_code or shipment.shipment_status in {"PRE_REGISTRADA", "ANULADA"}:
        shipping.fail("La etiqueta requiere un envío admitido.")
    buffer = BytesIO()
    qrcode.make(shipment.shipment_code, image_factory=SvgPathImage).save(buffer)
    return buffer.getvalue()
