from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.core.database import DbSession
from app.core.schemas import ApiResponseSchema
from app.modules.agencies.models import Agency
from app.modules.agencies.operations import require_operational_agency
from app.modules.identity.dependencies import require_permission

router = APIRouter(prefix="/destinations", tags=["Destinos"])


class DestinationResponse(ApiResponseSchema):
    agency_id: int
    agency_code: str
    district: str
    province: str | None
    department: str | None


@router.get("", response_model=list[DestinationResponse], summary="Listar agencias operativas")
def destinations(session: DbSession, actor: Annotated[object, Depends(require_permission("DESTINATIONS_READ"))]):
    require_operational_agency(session, actor)
    return [DestinationResponse.model_validate(agency) for agency in session.scalars(
        select(Agency).where(Agency.status == "ACTIVA").order_by(Agency.district, Agency.agency_id)
    )]
