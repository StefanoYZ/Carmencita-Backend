from datetime import UTC, datetime, timedelta
import hashlib

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import AuthError
from app.modules.clients.models import Client
from app.modules.clients.schemas import valid_ruc
from app.modules.payments.models import Payment
from app.modules.quotes.models import RouteTariff
from app.modules.receipts.models import Receipt, ReceiptAttempt, ReceiptFile, ReceiptFileVersion
from app.modules.receipts.schemas import ReceiptCreate, ReceiptResponse
from app.modules.shipments.service import scoped_shipment


def payment_scope(session: Session, actor, payment_id: int, *, lock=False):
    payment = session.get(Payment, payment_id)
    if payment is None:
        raise AuthError("RESOURCE_NOT_FOUND", "No se encontró el pago autorizado.", status_code=404)
    return payment, scoped_shipment(session, actor, payment.shipment_id, lock=lock)


def response(session: Session, receipt: Receipt) -> ReceiptResponse:
    fields = {field: getattr(receipt, field) for field in ReceiptResponse.model_fields if field not in {"files", "environment"}}
    return ReceiptResponse(**fields, files=list(session.scalars(select(ReceiptFile.kind).where(ReceiptFile.receipt_id == receipt.receipt_id).order_by(ReceiptFile.kind))))


def get_receipt(session: Session, actor, payment_id: int) -> ReceiptResponse:
    payment_scope(session, actor, payment_id)
    receipt = session.scalar(select(Receipt).where(Receipt.payment_id == payment_id))
    if receipt is None:
        raise AuthError("RESOURCE_NOT_FOUND", "El pago todavía no tiene comprobante.", status_code=404)
    return response(session, receipt)


def build_payload(receipt, payment, shipment, customer, company, tariff):
    subtotal, igv, total = float(shipment.price.subtotal), float(shipment.price.igv), float(payment.amount)
    description = "SERVICIO DE TRANSPORTE DE ENCOMIENDA"
    return {
        "ublVersion": "2.1", "tipoOperacion": "0101", "tipoDoc": "01" if receipt.receipt_type == "FACTURA" else "03",
        "serie": receipt.reserved_series, "correlativo": str(receipt.reserved_number),
        "fechaEmision": receipt.created_at.isoformat(), "tipoMoneda": "PEN",
        "formaPago": {"moneda": "PEN", "tipo": "Contado", "monto": total},
        "client": {"tipoDoc": {"DNI": "1", "RUC": "6", "CE": "4", "PASAPORTE": "7"}[customer.document_type],
                   "numDoc": customer.document_number, "rznSocial": customer.full_name},
        "company": company, "mtoOperGravadas": subtotal, "mtoIGV": igv, "totalImpuestos": igv,
        "valorVenta": subtotal, "subTotal": total, "mtoImpVenta": total,
        "details": [{"unidad": "ZZ", "cantidad": 1, "codProducto": str(receipt.payment_id),
                     "codProdSunat": "78101802", "descripcion": description, "mtoValorUnitario": subtotal,
                     "mtoValorVenta": subtotal, "mtoPrecioUnitario": total, "mtoBaseIgv": subtotal,
                     "igv": igv, "tipAfeIgv": "10", "totalImpuestos": igv, "porcentajeIgv": float(tariff.igv_rate * 100)}],
    }


async def issue(session: Session, actor, payment_id: int, payload: ReceiptCreate, provider, store) -> ReceiptResponse:
    payment, shipment = payment_scope(session, actor, payment_id, lock=True)
    if payment.payment_status != "APPROVED":
        raise AuthError("RECEIPT_PAYMENT_REQUIRED", "La emisión requiere un pago aprobado.", status_code=409)
    customer = session.get(Client, payment.payer_client_id)
    if payload.receipt_type == "FACTURA" and (customer.document_type != "RUC" or not valid_ruc(customer.document_number)):
        raise AuthError("RECEIPT_RUC_REQUIRED", "La factura requiere RUC válido del pagador.", status_code=422)
    receipt = session.scalar(select(Receipt).where(Receipt.payment_id == payment_id).with_for_update())
    if receipt and receipt.receipt_type != payload.receipt_type:
        raise AuthError("RESOURCE_CONFLICT", "El pago ya tiene una solicitud de otro tipo de comprobante.", status_code=409)
    attempt = session.get(ReceiptAttempt, str(payload.request_key))
    if attempt and (receipt is None or attempt.receipt_id != receipt.receipt_id):
        raise AuthError("RESOURCE_CONFLICT", "La clave de solicitud ya pertenece a otro comprobante.", status_code=409)
    if receipt and receipt.receipt_status == "ISSUED":
        return response(session, receipt)
    if attempt and attempt.status != "PENDING":
        if attempt.status == "FAILED":
            raise AuthError("RECEIPT_PROVIDER_UNAVAILABLE", "La solicitud anterior no fue exitosa; consulta el comprobante antes de un nuevo intento.", status_code=503)
        return response(session, receipt)
    if receipt is None:
        receipt = Receipt(payment_id=payment_id, receipt_type=payload.receipt_type, receipt_status="PENDING",
                          total_amount=payment.amount, currency="PEN", created_at=datetime.now(UTC), updated_at=datetime.now(UTC))
        session.add(receipt)
        session.flush()
    busy = session.scalar(select(ReceiptAttempt).where(
        ReceiptAttempt.receipt_id == receipt.receipt_id, ReceiptAttempt.status == "PENDING",
        ReceiptAttempt.started_at > datetime.now(UTC) - timedelta(seconds=30),
    ))
    if busy:
        raise AuthError("RECEIPT_PENDING", "Hay una emisión en curso. Consulta su resultado sin duplicarla.", status_code=409)
    if attempt is None:
        attempt = ReceiptAttempt(request_key=str(payload.request_key), receipt_id=receipt.receipt_id, status="PENDING")
        session.add(attempt)
    try:
        company, series = provider.configuration(receipt.receipt_type)
    except AuthError:
        if receipt.provider_payload is None:
            receipt.receipt_status = "OBSERVED"
        receipt.provider_status_code = "NOT_CONFIGURED"
        receipt.provider_message = "No se configuró un emisor/proveedor beta; no se emitió."
        attempt.status, attempt.completed_at = "FAILED", datetime.now(UTC)
        session.commit()
        raise
    # Never submit a fiscal number twice, even after a rejection, observation or
    # temporary configuration failure while reconciling an uncertain response.
    reconcile = receipt.provider_payload is not None
    if receipt.reserved_series is None:
        receipt.reserved_series = series
        receipt.reserved_number = session.execute(text(
            "INSERT INTO receipt_sequences(series,next_number) VALUES(:series,2) "
            "ON CONFLICT(series) DO UPDATE SET next_number=receipt_sequences.next_number+1 RETURNING next_number-1"
        ), {"series": series}).scalar_one()
    if receipt.provider_payload is None:
        receipt.provider_payload = build_payload(receipt, payment, shipment, customer, company, session.get(RouteTariff, shipment.price.tariff_id))
    receipt.receipt_status = "PENDING"
    receipt.provider_name = "LYCET_BETA"
    receipt.updated_at = datetime.now(UTC)
    rid, key, body = receipt.receipt_id, attempt.request_key, receipt.provider_payload
    session.commit()
    try:
        result = await provider.emit(body, reconcile=reconcile)
    except AuthError as error:
        receipt = session.scalar(select(Receipt).where(Receipt.receipt_id == rid).with_for_update())
        receipt.provider_status_code = "UNKNOWN"
        receipt.provider_message = "Resultado sin verificar; requiere consulta del mismo documento fiscal."
        attempt = session.get(ReceiptAttempt, key)
        attempt.status, attempt.completed_at = "FAILED", datetime.now(UTC)
        session.commit()
        raise error
    receipt = session.scalar(select(Receipt).where(Receipt.receipt_id == rid).with_for_update().execution_options(populate_existing=True))
    if receipt.receipt_status == "ISSUED":
        return response(session, receipt)
    created_keys = []
    try:
        # Current downloads are one verified response, never a mixture of old
        # optional artifacts and a new CDR. Previous objects remain in history.
        for previous in session.scalars(select(ReceiptFile).where(ReceiptFile.receipt_id == rid)):
            if previous.kind not in result.files:
                session.delete(previous)
        for kind, content in result.files.items():
            if kind not in {"pdf", "xml", "cdr"}:
                continue
            mime = {"pdf": "application/pdf", "xml": "application/xml", "cdr": "application/zip"}[kind]
            object_key = store.put(content, mime)
            created_keys.append(object_key)
            digest = hashlib.sha256(content).hexdigest()
            session.add(ReceiptFileVersion(
                receipt_id=rid, request_key=key, kind=kind, object_key=object_key,
                content_type=mime, sha256=digest, result_status=result.status, provider_status_code=result.code,
            ))
            existing = session.get(ReceiptFile, (rid, kind))
            if existing is None:
                session.add(ReceiptFile(receipt_id=rid, kind=kind, object_key=object_key, content_type=mime, sha256=digest))
            else:
                existing.object_key, existing.content_type, existing.sha256 = object_key, mime, digest
        receipt.receipt_status = result.status
        receipt.provider_status_code = result.code
        receipt.provider_reference = result.reference
        receipt.provider_message = {"ISSUED": "Aceptado por el proveedor beta.", "OBSERVED": "Observado por el proveedor beta.", "REJECTED": "Rechazado por el proveedor beta."}[result.status]
        if result.status == "ISSUED":
            receipt.series, receipt.number = receipt.reserved_series, receipt.reserved_number
            receipt.issued_at = datetime.now(UTC)
        attempt = session.get(ReceiptAttempt, key)
        attempt.status, attempt.completed_at = "COMPLETED", datetime.now(UTC)
        receipt.updated_at = datetime.now(UTC)
        session.commit()
    except Exception:
        session.rollback()
        for object_key in created_keys:
            store.delete(object_key)
        raise
    return response(session, receipt)
