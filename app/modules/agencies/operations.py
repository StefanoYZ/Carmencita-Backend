from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AuthError
from app.modules.agencies.models import Agency
from app.modules.identity.models import InternalUser


def require_operational_agency(session: Session, actor: InternalUser, *, lock: bool = False) -> None:
    """Configuration access to an inactive agency does not grant operational access."""
    if actor.role.role_name == "ADMIN":
        return
    statement = select(Agency).where(Agency.agency_id == actor.agency_id)
    if lock:
        statement = statement.with_for_update()
    agency = session.scalar(statement)
    if agency is None or agency.status != "ACTIVA":
        raise AuthError("AUTH_FORBIDDEN", "La operación requiere una agencia activa.", status_code=403)
