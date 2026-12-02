from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AuthError
from app.modules.clients.models import Client
from app.modules.clients.schemas import ClientCreate, ClientResponse, ClientUpdate, DocumentInput


def create_client(session: Session, payload: ClientCreate) -> ClientResponse:
    client = Client(**payload.model_dump())
    session.add(client)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise AuthError("RESOURCE_CONFLICT", "El documento ya está registrado; busca el cliente y utiliza la actualización explícita.", status_code=409) from None
    return ClientResponse.model_validate(client)


def search_client(session: Session, document: DocumentInput) -> ClientResponse:
    client = session.scalar(select(Client).where(
        Client.document_type == document.document_type, Client.document_number == document.document_number,
    ))
    if client is None:
        raise AuthError("RESOURCE_NOT_FOUND", "No se encontró un cliente con ese documento.", status_code=404)
    return ClientResponse.model_validate(client)


def update_client(session: Session, client_id: int, payload: ClientUpdate) -> ClientResponse:
    client = session.scalar(select(Client).where(Client.client_id == client_id).with_for_update())
    if client is None:
        raise AuthError("RESOURCE_NOT_FOUND", "No se encontró el cliente solicitado.", status_code=404)
    for field, value in payload.model_dump().items():
        setattr(client, field, value)
    client.updated_at = datetime.now(UTC)
    session.commit()
    return ClientResponse.model_validate(client)
