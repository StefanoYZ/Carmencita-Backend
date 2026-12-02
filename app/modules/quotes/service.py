from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.errors import AuthError
from app.modules.agencies.models import Agency
from app.modules.identity.models import InternalUser
from app.modules.quotes.models import RouteTariff
from app.modules.quotes.schemas import QuoteInput, QuoteResponse, RouteInput, TariffCreate, TariffResponse


def validate_route(session: Session, route: RouteInput, *, lock: bool = False) -> None:
    statement = select(Agency).where(
        Agency.agency_id.in_((route.origin_agency_id, route.destination_agency_id)),
    ).order_by(Agency.agency_id)
    if lock:
        statement = statement.with_for_update()
    agencies = list(session.scalars(statement))
    if len(agencies) != 2 or any(agency.status != "ACTIVA" for agency in agencies):
        raise AuthError("ROUTE_UNAVAILABLE", "La ruta requiere dos agencias activas diferentes.", status_code=409)


def create_tariff(session: Session, actor: InternalUser, payload: TariffCreate) -> TariffResponse:
    if actor.role.role_name != "ADMIN":
        raise AuthError("AUTH_FORBIDDEN", "Solo el administrador global configura tarifas.", status_code=403)
    validate_route(session, payload, lock=True)
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(7162439102244)"))
    filters = (
        RouteTariff.origin_agency_id == payload.origin_agency_id,
        RouteTariff.destination_agency_id == payload.destination_agency_id,
    )
    previous = session.scalar(select(RouteTariff).where(*filters, RouteTariff.is_active.is_(True)).with_for_update())
    version = (session.scalar(select(func.max(RouteTariff.version)).where(*filters)) or 0) + 1
    if previous:
        previous.is_active = False
        session.flush()
    tariff = RouteTariff(**payload.model_dump(), version=version, created_by_user_id=actor.user_id)
    session.add(tariff)
    session.commit()
    return TariffResponse.model_validate(tariff)


def calculate(payload: QuoteInput, tariff: RouteTariff) -> QuoteResponse:
    """Reuse the legacy additive formula, not float rounding or silent fallback rates."""
    def money(value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    volume = payload.length_cm * payload.width_cm * payload.height_cm / Decimal("1000000")
    weight_cost = money(payload.weight_kg * tariff.weight_rate)
    volume_cost = money(volume * tariff.volume_rate)
    surcharge = {"BAJA": Decimal("0"), "MEDIA": tariff.medium_surcharge, "ALTA": tariff.high_surcharge}[payload.fragility]
    subtotal = money(tariff.base_rate + weight_cost + volume_cost + surcharge)
    igv = money(subtotal * tariff.igv_rate)
    total = subtotal + igv
    if total > Decimal("99999999.99"):
        raise AuthError("QUOTE_AMOUNT_EXCEEDED", "El importe excede el límite operativo.", status_code=422)
    return QuoteResponse(
        tariff_id=tariff.tariff_id, tariff_version=tariff.version,
        origin_agency_id=payload.origin_agency_id, destination_agency_id=payload.destination_agency_id,
        base_rate=money(tariff.base_rate), weight_cost=weight_cost, volume_m3=volume,
        volume_cost=volume_cost, fragility_surcharge=money(surcharge), subtotal=subtotal,
        igv_rate=tariff.igv_rate, igv=igv, total=total,
    )


def quote(session: Session, payload: QuoteInput) -> QuoteResponse:
    validate_route(session, payload)
    tariff = session.scalar(select(RouteTariff).where(
        RouteTariff.origin_agency_id == payload.origin_agency_id,
        RouteTariff.destination_agency_id == payload.destination_agency_id,
        RouteTariff.is_active.is_(True),
    ))
    if tariff is None:
        raise AuthError("ROUTE_NOT_CONFIGURED", "La ruta no tiene una tarifa configurada.", status_code=409)
    return calculate(payload, tariff)
