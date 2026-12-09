from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
import unicodedata
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.core.schemas import ApiResponseSchema, ApiSchema
from app.modules.clients.schemas import ClientCreate
from app.modules.quotes.schemas import QuoteInput

ContentType = Literal["DOCUMENTOS", "ALIMENTOS", "ELECTRODOMESTICOS", "MEDICAMENTOS", "OTROS"]
CollectionMode = Literal["ORIGIN", "DESTINATION"]
BaseOrientation = Literal["LARGO_ANCHO", "LARGO_ALTO", "ANCHO_ALTO"]
ShipmentStatus = Literal["PRE_REGISTRADA", "REGISTRADA", "EN_PREPARACION", "EN_TRANSITO", "EN_DESTINO", "ENTREGADA", "ANULADA"]
PIN = Annotated[str, Field(pattern=r"^[0-9]{4}$")]
PRIVACY_NOTICE_VERSION = "2026-12-02"


class ShipmentDetails(QuoteInput):
    description: str = Field(min_length=3, max_length=255)
    content_type: ContentType
    base_orientation: BaseOrientation | None = None

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value):
        value = " ".join(value.split())
        if len(value) < 3 or any(ord(character) < 32 for character in value):
            raise ValueError("Describe el contenido declarado.")
        return value

    @model_validator(mode="after")
    def safe_content_orientation(self):
        if self.content_type == "DOCUMENTOS":
            if self.weight_kg > Decimal("1.5"):
                raise ValueError("Un sobre de documentos no puede superar 1.5 kg.")
            self.base_orientation = None
        elif self.base_orientation is None:
            raise ValueError("Selecciona la cara base del paquete.")
        description = unicodedata.normalize("NFKD", self.description.casefold()).encode("ascii", "ignore").decode()
        upright = self.content_type == "ELECTRODOMESTICOS" or self.fragility == "ALTA" or any(
            keyword in description for keyword in ("refrigerador", "lavadora", "congelador", "microondas", "licuadora")
        )
        if upright and self.content_type != "DOCUMENTOS":
            vertical = {"LARGO_ANCHO": self.height_cm, "LARGO_ALTO": self.width_cm, "ANCHO_ALTO": self.length_cm}[self.base_orientation]
            if vertical * Decimal("1.3") < max(self.length_cm, self.width_cm, self.height_cm):
                raise ValueError("La cara base no mantiene vertical el contenido frágil.")
        return self

    def quote_input(self) -> QuoteInput:
        return QuoteInput(
            originAgencyId=self.origin_agency_id, destinationAgencyId=self.destination_agency_id,
            weightKg=self.weight_kg, lengthCm=self.length_cm, widthCm=self.width_cm, heightCm=self.height_cm,
            fragility=self.fragility,
        )


class InternalShipmentCreate(ShipmentDetails):
    request_key: UUID
    sender_client_id: Annotated[int, Field(ge=1)]
    receiver_client_id: Annotated[int, Field(ge=1)]
    delivery_pin: PIN
    collection_mode: Literal["DESTINATION"]


class PublicPreRegistration(ShipmentDetails):
    request_key: UUID
    sender: ClientCreate
    receiver: ClientCreate
    delivery_pin: PIN
    collection_mode: CollectionMode
    privacy_accepted: Literal[True]
    privacy_notice_version: Literal["2026-12-02"]


class ShipmentUpdate(ShipmentDetails):
    sender_client_id: Annotated[int, Field(ge=1)]
    receiver_client_id: Annotated[int, Field(ge=1)]


class CancellationInput(ApiSchema):
    reason_code: Literal["ANULADO_SECRETARIA", "ANULADO_AGENCIA_INACTIVA"]
    customer_declines_agency_change: bool = False


class ShipmentResponse(ApiResponseSchema):
    shipment_id: int
    pre_registration_code: str | None
    shipment_code: str | None
    shipment_status: ShipmentStatus
    register_channel: Literal["INTERNO", "EXTERNO"]
    collection_mode: CollectionMode
    sender_client_id: int
    receiver_client_id: int
    sender_phone: str
    receiver_phone: str
    origin_agency_id: int
    destination_agency_id: int
    description: str
    content_type: ContentType
    weight_kg: Decimal
    length_cm: Decimal
    width_cm: Decimal
    height_cm: Decimal
    volume_cm3: Decimal
    fragility: Literal["BAJA", "MEDIA", "ALTA"]
    base_orientation: BaseOrientation | None
    pre_registered_at: datetime | None
    registered_at: datetime | None
    canceled_at: datetime | None
    cancellation_reason_code: str | None
    tariff_id: int
    subtotal: Decimal
    igv: Decimal
    total: Decimal
    price_locked: bool
    agencies_active: bool


class PreRegistrationResponse(ApiResponseSchema):
    pre_registration_code: str
    expires_at: datetime
    total: Decimal
    currency: Literal["PEN"] = "PEN"
