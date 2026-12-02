from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import DbSession
from app.core.public_limits import enforce_public_limit
from app.modules.agencies.models import Agency
from app.modules.agencies.operations import require_operational_agency
from app.modules.destinations.schemas import DestinationResponse
from app.modules.identity.dependencies import require_permission
from app.modules.quotes.models import RouteTariff
from app.modules.quotes.schemas import QuoteInput, QuoteResponse, TariffCreate, TariffResponse
from app.modules.quotes import service

router = APIRouter(tags=["Cotización"])
ManageTariffs = Annotated[object, Depends(require_permission("TARIFFS_MANAGE"))]


@router.get("/tariffs", response_model=list[TariffResponse], summary="Consultar tarifas vigentes")
def tariffs(session: DbSession, actor: ManageTariffs):
    return [TariffResponse.model_validate(tariff) for tariff in session.scalars(
        select(RouteTariff).where(RouteTariff.is_active.is_(True)).order_by(RouteTariff.tariff_id)
    )]


@router.post("/tariffs", response_model=TariffResponse, status_code=201, summary="Versionar tarifa de ruta")
def create_tariff(payload: TariffCreate, session: DbSession, actor: ManageTariffs):
    return service.create_tariff(session, actor, payload)


@router.post("/quotes", response_model=QuoteResponse, summary="Calcular cotización de envío")
def quote(payload: QuoteInput, session: DbSession, actor: Annotated[object, Depends(require_permission("QUOTES_CREATE"))]):
    require_operational_agency(session, actor)
    return service.quote(session, payload)


async def public_quota(request: Request):
    settings = get_settings()
    await enforce_public_limit(request, "quotes", limit=settings.public_quote_limit, window=settings.public_quote_window_seconds)


@router.get("/public/destinations", response_model=list[DestinationResponse], summary="Consultar rutas públicas disponibles", dependencies=[Depends(public_quota)])
def public_destinations(session: DbSession):
    return [DestinationResponse.model_validate(agency) for agency in session.scalars(
        select(Agency).where(Agency.status == "ACTIVA").order_by(Agency.district, Agency.agency_id)
    )]


@router.post("/public/quotes", response_model=QuoteResponse, summary="Cotizar envío sin cuenta", dependencies=[Depends(public_quota)])
def public_quote(payload: QuoteInput, session: DbSession):
    return service.quote(session, payload)
