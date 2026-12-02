from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Path
from fastapi.responses import Response
from sqlalchemy import select

from app.core.artifacts import get_artifact_store, verified_bytes
from app.core.database import DbSession
from app.core.errors import AuthError
from app.modules.agencies.operations import require_operational_agency
from app.modules.identity.dependencies import require_permission
from app.modules.receipts import service
from app.modules.receipts.models import Receipt, ReceiptFile
from app.modules.receipts.provider import get_receipt_provider
from app.modules.receipts.schemas import ReceiptCreate, ReceiptResponse

router = APIRouter(tags=["Comprobantes"])
ReadReceipts = Annotated[object, Depends(require_permission("RECEIPTS_READ"))]
IssueReceipts = Annotated[object, Depends(require_permission("RECEIPTS_ISSUE"))]
Store = Annotated[object, Depends(get_artifact_store)]


@router.get("/payments/{payment_id}/receipt", response_model=ReceiptResponse, summary="Consultar comprobante del pago")
def get_receipt(payment_id: Annotated[int, Path(ge=1)], session: DbSession, actor: ReadReceipts):
    return service.get_receipt(session, actor, payment_id)


@router.post("/payments/{payment_id}/receipt", response_model=ReceiptResponse, summary="Emitir comprobante del pago")
async def issue(payment_id: Annotated[int, Path(ge=1)], payload: ReceiptCreate, session: DbSession,
                actor: IssueReceipts, store: Store, provider: Annotated[object, Depends(get_receipt_provider)]):
    require_operational_agency(session, actor)
    return await service.issue(session, actor, payment_id, payload, provider, store)


@router.get("/receipts/{receipt_id}/files/{kind}", summary="Descargar archivo autorizado")
def download(receipt_id: Annotated[int, Path(ge=1)], kind: Literal["pdf", "xml", "cdr"], session: DbSession, actor: ReadReceipts, store: Store):
    receipt = session.get(Receipt, receipt_id)
    if receipt is None:
        raise AuthError("RESOURCE_NOT_FOUND", "No se encontró el comprobante.", status_code=404)
    service.payment_scope(session, actor, receipt.payment_id)
    artifact = session.get(ReceiptFile, (receipt_id, kind))
    if artifact is None:
        raise AuthError("RESOURCE_NOT_FOUND", "El archivo no está habilitado.", status_code=404)
    return Response(verified_bytes(store, artifact.object_key, artifact.sha256), media_type=artifact.content_type,
                    headers={"Content-Disposition": f'attachment; filename="comprobante-{receipt_id}.{kind if kind != "cdr" else "zip"}"',
                             "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
