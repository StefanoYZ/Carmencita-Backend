from datetime import datetime
from typing import Annotated, Literal
from pydantic import Field, field_validator
from app.core.schemas import ApiSchema, ApiResponseSchema
from app.modules.clients.schemas import ClientFields

ShipmentCode = Annotated[str, Field(pattern=r"^L[0-9]{9,14}$")]


class DeliveryInput(ApiSchema):
    # Pickup identity is deliberately separate from the shared client directory.
    shipment_code: ShipmentCode
    receiver_dni: Annotated[str, Field(pattern=r"^[0-9]{8}$")]
    delivery_pin: Annotated[str, Field(pattern=r"^[0-9]{4}$", repr=False)]
    full_name: Annotated[str, Field(min_length=1, max_length=100)]
    phone: Annotated[str, Field(min_length=1, max_length=15)]

    @field_validator("full_name", "phone")
    @classmethod
    def required_text(cls, value):
        return ClientFields.required_text(value)

    @field_validator("phone")
    @classmethod
    def valid_phone(cls, value):
        return ClientFields.validate_phone(value)


class DeliveryResponse(ApiResponseSchema):
    delivery_id: int
    shipment_id: int
    receiver_type: Literal["DESTINATARIO", "TERCERO_AUTORIZADO"]
    receiver_document_type: str
    receiver_document_number: str
    receiver_name: str
    receiver_phone: str
    delivered_at: datetime


class PublicTracking(ApiResponseSchema):
    shipment_code: str
    origin: str
    destination: str
    shipment_status: str
    receiver_name: str
