from fastapi import APIRouter, Depends

from app.core.database import DbSession
from app.modules.agencies import service
from app.modules.agencies.schemas import AgencyAdminCreate, AgencyCreate, AgencyResponse, AgencyUpdate, AgencyUserCreate
from app.modules.identity.dependencies import RefreshService, require_permission
from app.modules.identity import management
from app.modules.identity.schemas import UserResponse

router = APIRouter(prefix="/agencies", tags=["agencies"])


@router.get("", response_model=list[AgencyResponse], summary="Listar agencias autorizadas")
def list_agencies(session: DbSession, actor=Depends(require_permission("AGENCIES_READ"))):
    return service.list_agencies(session, actor)


@router.post("", response_model=AgencyResponse, status_code=201, summary="Registrar agencia inactiva")
def create_agency(payload: AgencyCreate, session: DbSession, actor=Depends(require_permission("AGENCIES_CREATE"))):
    return service.create_agency(session, actor, payload)


@router.get("/{agency_id}", response_model=AgencyResponse, summary="Consultar agencia autorizada")
def get_agency(agency_id: int, session: DbSession, actor=Depends(require_permission("AGENCIES_READ"))):
    return service.response(session, service.scoped_agency(session, agency_id, actor))


@router.patch("/{agency_id}", response_model=AgencyResponse, summary="Actualizar datos de agencia")
def update_agency(agency_id: int, payload: AgencyUpdate, session: DbSession, actor=Depends(require_permission("AGENCIES_UPDATE"))):
    return service.update_agency(session, actor, agency_id, payload)


@router.post("/{agency_id}/agency-admin", response_model=AgencyResponse, status_code=201, summary="Asignar administrador de agencia")
async def assign_admin(agency_id: int, payload: AgencyAdminCreate, session: DbSession, refresh_service: RefreshService, actor=Depends(require_permission("AGENCIES_ASSIGN_ADMIN"))):
    return await service.assign_administrator(session, actor, agency_id, payload, refresh_service, replace=False)


@router.put("/{agency_id}/agency-admin", response_model=AgencyResponse, summary="Reemplazar administrador de agencia")
async def replace_admin(agency_id: int, payload: AgencyAdminCreate, session: DbSession, refresh_service: RefreshService, actor=Depends(require_permission("AGENCIES_ASSIGN_ADMIN"))):
    return await service.assign_administrator(session, actor, agency_id, payload, refresh_service, replace=True)


@router.post("/{agency_id}/activate", response_model=AgencyResponse, summary="Activar agencia configurada")
async def activate(agency_id: int, session: DbSession, refresh_service: RefreshService, actor=Depends(require_permission("AGENCIES_CHANGE_STATUS"))):
    return await service.set_active(session, actor, agency_id, True, refresh_service)


@router.post("/{agency_id}/deactivate", response_model=AgencyResponse, summary="Desactivar agencia operativa")
async def deactivate(agency_id: int, session: DbSession, refresh_service: RefreshService, actor=Depends(require_permission("AGENCIES_CHANGE_STATUS"))):
    return await service.set_active(session, actor, agency_id, False, refresh_service)


@router.get("/{agency_id}/users", response_model=list[UserResponse], summary="Listar usuarios de agencia")
def list_users(agency_id: int, session: DbSession, actor=Depends(require_permission("USERS_READ"))):
    service.scoped_agency(session, agency_id, actor)
    return management.list_users(session, actor, agency_id=agency_id)


@router.post("/{agency_id}/users", response_model=UserResponse, status_code=201, summary="Crear identidad de agencia")
def create_user(agency_id: int, payload: AgencyUserCreate, session: DbSession, actor=Depends(require_permission("USERS_CREATE")), _assignment=Depends(require_permission("USERS_ASSIGN_ROLE"))):
    return service.create_operational_user(session, actor, agency_id, payload)
