from datetime import date
from typing import Annotated
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from app.core.database import DbSession
from app.modules.identity.dependencies import require_permission
from app.modules.shipments.schemas import ShipmentStatus
from app.modules.reports.service import operational_csv

router = APIRouter(tags=["Reportes"])
Export = Annotated[object,Depends(require_permission("REPORTS_EXPORT"))]


@router.get("/reports/operational.csv",summary="Exportar reporte operativo autorizado")
def operational(session: DbSession, actor: Export,
    from_date: Annotated[date,Query(alias="fromDate")], to_date: Annotated[date,Query(alias="toDate")],
    agency_id: Annotated[int | None,Query(alias="agencyId",ge=1)]=None, status: ShipmentStatus | None=None,
    code: Annotated[str | None,Query(pattern=r"^[LP][A-Z0-9]{9,14}$")]=None):
    content = operational_csv(session,actor,from_date=from_date,to_date=to_date,agency_id=agency_id,status=status,code=code)
    return Response(content,media_type="text/csv; charset=utf-8",headers={
        "Content-Disposition":f'attachment; filename="operaciones-{from_date}-{to_date}.csv"',
        "Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
    })
