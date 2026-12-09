from typing import Annotated

from fastapi import APIRouter, Depends, Path

from app.core.database import DbSession
from app.modules.agencies.operations import require_operational_agency
from app.modules.clients import service
from app.modules.clients.provider import ReniecProvider, get_identity_provider
from app.modules.clients.schemas import ClientCreate, ClientResponse, ClientUpdate, DocumentInput, IdentityLookup, IdentityResponse
from app.modules.identity.dependencies import require_permission

router = APIRouter(prefix="/clients", tags=["Clientes"])
ReadClients = Annotated[object, Depends(require_permission("CLIENTS_READ"))]
CreateClients = Annotated[object, Depends(require_permission("CLIENTS_CREATE"))]
UpdateClients = Annotated[object, Depends(require_permission("CLIENTS_UPDATE"))]


@router.post("", response_model=ClientResponse, status_code=201, summary="Registrar cliente validado")
def create_client(payload: ClientCreate, session: DbSession, actor: CreateClients):
    require_operational_agency(session, actor, lock=True)
    return service.create_client(session, payload)


@router.post("/search", response_model=ClientResponse, summary="Buscar cliente por documento")
def search_client(payload: DocumentInput, session: DbSession, actor: ReadClients):
    require_operational_agency(session, actor)
    return service.search_client(session, payload)


@router.patch("/{client_id}", response_model=ClientResponse, summary="Actualizar contacto del cliente")
def update_client(client_id: Annotated[int, Path(ge=1)], payload: ClientUpdate, session: DbSession, actor: UpdateClients):
    require_operational_agency(session, actor, lock=True)
    return service.update_client(session, client_id, payload)


@router.post("/identity-lookup", response_model=IdentityResponse, summary="Consultar identidad en RENIEC")
async def lookup_identity(
    payload: IdentityLookup, session: DbSession, actor: CreateClients,
    provider: Annotated[ReniecProvider, Depends(get_identity_provider)],
):
    require_operational_agency(session, actor)
    return await provider.lookup(payload.dni)
