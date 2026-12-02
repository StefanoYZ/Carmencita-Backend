from datetime import datetime
import re
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.core.schemas import ApiResponseSchema, ApiSchema

DocumentType = Literal["DNI", "RUC", "CE", "PASAPORTE"]


def valid_ruc(value: str) -> bool:
    if not re.fullmatch(r"[0-9]{11}", value) or value[:2] not in {"10", "15", "16", "17", "20"}:
        return False
    checksum = 11 - sum(int(digit) * weight for digit, weight in zip(value[:10], (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return int(value[-1]) == (0 if checksum == 10 else 1 if checksum == 11 else checksum)


class DocumentInput(ApiSchema):
    document_type: DocumentType
    document_number: str = Field(min_length=1, max_length=20)

    @field_validator("document_type", "document_number", mode="before")
    @classmethod
    def normalize_document(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_document(self):
        number = self.document_number
        if self.document_type == "DNI" and not re.fullmatch(r"[0-9]{8}", number):
            raise ValueError("El DNI debe tener ocho dígitos.")
        if self.document_type == "RUC" and not valid_ruc(number):
            raise ValueError("El RUC no tiene un formato o dígito verificador válido.")
        if self.document_type in {"CE", "PASAPORTE"} and not re.fullmatch(r"[A-Z0-9]{5,20}", number):
            raise ValueError("El documento debe tener entre cinco y veinte caracteres alfanuméricos.")
        return self


class ClientFields(ApiSchema):
    full_name: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=1, max_length=15)
    email: str | None = Field(default=None, max_length=100)

    @field_validator("full_name", "phone")
    @classmethod
    def required_text(cls, value):
        value = " ".join(value.split())
        if not value or any(ord(character) < 32 for character in value):
            raise ValueError("El campo obligatorio debe contener texto válido.")
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value):
        if not re.fullmatch(r"[0-9+() -]+", value) or len(re.sub(r"[^0-9]", "", value)) < 7:
            raise ValueError("El teléfono debe contener al menos siete dígitos.")
        return value

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):
        if value is None or not value.strip():
            return None
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("El correo electrónico no es válido.")
        return value


class ClientCreate(DocumentInput, ClientFields):
    pass


class ClientUpdate(ClientFields):
    """Full editable contact form; document identity is immutable."""


class ClientResponse(ApiResponseSchema):
    client_id: int
    document_type: DocumentType
    document_number: str
    full_name: str
    phone: str
    email: str | None
    created_at: datetime
    updated_at: datetime


class IdentityLookup(ApiSchema):
    dni: Annotated[str, Field(pattern=r"^[0-9]{8}$")]


class IdentityResponse(ApiResponseSchema):
    document_number: str
    full_name: str = Field(min_length=1, max_length=100)
