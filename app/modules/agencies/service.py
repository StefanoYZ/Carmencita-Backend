from datetime import UTC, datetime
import re
import unicodedata

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.errors import AuthError
from app.core.security import hash_password
from app.modules.agencies.models import Agency, AgencyAdminAssignment
from app.modules.agencies.schemas import AgencyAdminCreate, AgencyCreate, AgencyResponse, AgencyUpdate, AgencyUserCreate
from app.modules.identity.authorization import AGENCY_ADMIN_DEFAULT_PERMISSIONS
from app.modules.identity.management import build_user_response
from app.modules.identity.models import InternalUser, Permission, Role


def fail(message: str, status: int = 409):
    code = {403: "AUTH_FORBIDDEN", 404: "RESOURCE_NOT_FOUND", 422: "VALIDATION_ERROR"}.get(status, "RESOURCE_CONFLICT")
    raise AuthError(code, message, status_code=status)


def require_global(user: InternalUser) -> None:
    if user.role.role_name != "ADMIN":
        fail("Solo el administrador global puede realizar esta operación.", 403)


async def revoke_sessions(refresh_service, user_id: int) -> None:
    try:
        await refresh_service.revoke_user(str(user_id))
    except Exception as error:
        raise AuthError(
            "AUTH_REFRESH_UNAVAILABLE", "El servicio de sesiones no está disponible; no se aplicó el cambio.",
            status_code=503,
        ) from error


def scoped_agency(session: Session, agency_id: int, actor: InternalUser, *, lock: bool = False) -> Agency:
    if actor.role.role_name != "ADMIN" and (
        actor.role.role_name != "AGENCY_ADMIN" or actor.agency_id != agency_id
    ):
        fail("No se encontró la agencia solicitada.", 404)
    statement = select(Agency).where(Agency.agency_id == agency_id)
    if lock:
        statement = statement.with_for_update()
    agency = session.scalar(statement)
    if agency is None:
        fail("No se encontró la agencia solicitada.", 404)
    if lock and actor.role.role_name != "ADMIN":
        session.refresh(actor, attribute_names=["is_active", "auth_version"])
        if not actor.is_active:
            raise AuthError("AUTH_INVALID_TOKEN", "La cuenta ya no está activa.", status_code=401)
    return agency


def response(session: Session, agency: Agency) -> AgencyResponse:
    administrator = session.scalar(select(AgencyAdminAssignment.user_id).where(AgencyAdminAssignment.agency_id == agency.agency_id))
    return AgencyResponse(
        agency_id=agency.agency_id, agency_code=agency.agency_code, district=agency.district,
        province=agency.province, department=agency.department, address=agency.address,
        phone=agency.phone, status=agency.status, administrator_user_id=administrator,
    )


def list_agencies(session: Session, actor: InternalUser) -> list[AgencyResponse]:
    statement = select(Agency).order_by(Agency.agency_id)
    if actor.role.role_name != "ADMIN":
        statement = statement.where(Agency.agency_id == actor.agency_id)
    return [response(session, agency) for agency in session.scalars(statement)]


def create_agency(session: Session, actor: InternalUser, payload: AgencyCreate) -> AgencyResponse:
    require_global(actor)
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(7162439102243)"))
    normalized = unicodedata.normalize("NFKD", payload.district).encode("ascii", "ignore").decode().upper()
    segment = re.sub(r"[^A-Z0-9]+", "_", normalized).strip("_")[:24] or "AGENCIA"
    base = f"AG_{segment}"
    code = base
    suffix = 0
    while session.scalar(select(Agency.agency_id).where(Agency.agency_code == code)) is not None:
        suffix += 1
        tail = f"_{suffix:02}"
        code = base[:30 - len(tail)] + tail
    agency = Agency(**payload.model_dump(), agency_code=code, status="INACTIVA")
    session.add(agency)
    session.commit()
    return response(session, agency)


def update_agency(session: Session, actor: InternalUser, agency_id: int, payload: AgencyUpdate) -> AgencyResponse:
    require_global(actor)
    agency = scoped_agency(session, agency_id, actor, lock=True)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(agency, key, value)
    agency.updated_at = datetime.now(UTC)
    session.commit()
    return response(session, agency)


async def assign_administrator(session: Session, actor: InternalUser, agency_id: int, payload: AgencyAdminCreate, refresh_service, *, replace: bool):
    require_global(actor)
    agency = scoped_agency(session, agency_id, actor, lock=True)
    assignment = session.get(AgencyAdminAssignment, agency_id)
    if assignment is not None and not replace:
        fail("La agencia ya tiene administrador; utiliza el reemplazo explícito.")
    if assignment is None and replace:
        fail("La agencia todavía no tiene un administrador para reemplazar.", 404)
    role = session.scalar(
        select(Role).where(Role.role_name == "AGENCY_ADMIN", Role.is_active.is_(True))
        .options(selectinload(Role.permissions)).with_for_update()
    )
    if role is None:
        fail("Sincroniza el catálogo de autorización antes de asignar administradores.")
    if not role.permissions_configured:
        previous_assignment = session.scalar(select(AgencyAdminAssignment.agency_id).limit(1))
        if not role.permissions and previous_assignment is None:
            role.permissions = list(session.scalars(
                select(Permission).where(Permission.permission_name.in_(AGENCY_ADMIN_DEFAULT_PERMISSIONS))
            ))
        role.permissions_configured = True
    now = datetime.now(UTC)
    if assignment:
        previous = session.scalar(select(InternalUser).where(InternalUser.user_id == assignment.user_id).with_for_update())
        await revoke_sessions(refresh_service, previous.user_id)
        previous.is_active = False
        previous.auth_version += 1
        previous.updated_at = now
    user = InternalUser(
        username=payload.username.lower(), password_hash=hash_password(payload.password),
        full_name=" ".join(payload.full_name.split()), phone=payload.phone.strip(),
        agency_id=agency.agency_id, role=role, is_active=True, created_at=now, updated_at=now,
    )
    try:
        session.add(user)
        session.flush()
        if assignment:
            assignment.user_id = user.user_id
        else:
            session.add(AgencyAdminAssignment(agency_id=agency_id, user_id=user.user_id, created_by_user_id=actor.user_id))
        session.commit()
    except IntegrityError:
        session.rollback()
        fail("El usuario o teléfono ya están registrados.")
    return response(session, agency)


async def set_active(session: Session, actor: InternalUser, agency_id: int, active: bool, refresh_service) -> AgencyResponse:
    require_global(actor)
    agency = scoped_agency(session, agency_id, actor, lock=True)
    if active:
        administrator = session.scalar(
            select(InternalUser).join(AgencyAdminAssignment, AgencyAdminAssignment.user_id == InternalUser.user_id)
            .where(
                AgencyAdminAssignment.agency_id == agency_id, InternalUser.is_active.is_(True),
                InternalUser.agency_id == agency_id,
                InternalUser.role.has(Role.role_name == "AGENCY_ADMIN"),
            )
        )
        if administrator is None:
            fail("La activación requiere un administrador de agencia activo.")
    elif agency.status != "INACTIVA":
        users = list(session.scalars(
            select(InternalUser).where(
                InternalUser.agency_id == agency_id,
                InternalUser.role.has(Role.role_name.in_(("SECRETARY", "LOADER"))),
            ).with_for_update()
        ))
        for user in users:
            await revoke_sessions(refresh_service, user.user_id)
            user.auth_version += 1
    agency.status = "ACTIVA" if active else "INACTIVA"
    agency.updated_at = datetime.now(UTC)
    session.commit()
    return response(session, agency)


def create_operational_user(session: Session, actor: InternalUser, agency_id: int, payload: AgencyUserCreate):
    agency = scoped_agency(session, agency_id, actor, lock=True)
    role = session.get(Role, payload.role_id)
    if role is None or not role.is_active or role.role_name not in {"SECRETARY", "LOADER", "DRIVER"}:
        fail("Selecciona un rol operativo aprobado.", 422)
    is_driver = role.role_name == "DRIVER"
    if is_driver and (payload.username is not None or payload.password is not None):
        fail("El conductor se registra sin credenciales.", 422)
    if not is_driver and (not payload.username or not payload.password):
        fail("Las cuentas autenticables requieren usuario y contraseña.", 422)
    now = datetime.now(UTC)
    user = InternalUser(
        username=payload.username.lower() if payload.username else None,
        password_hash=hash_password(payload.password) if payload.password else None,
        full_name=" ".join(payload.full_name.split()), phone=payload.phone.strip(),
        agency_id=agency.agency_id, role=role, created_at=now, updated_at=now,
    )
    try:
        session.add(user)
        session.commit()
    except IntegrityError:
        session.rollback()
        fail("El usuario o teléfono ya están registrados.")
    return build_user_response(user)
