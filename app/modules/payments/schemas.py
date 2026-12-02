from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, SecretStr, model_validator

from app.core.schemas import ApiResponseSchema, ApiSchema
from app.modules.clients.schemas import DocumentInput
from app.modules.shipments.schemas import ShipmentDetails, PIN

Reference = Annotated[str, Field(min_length=1, max_length=50, pattern=r"^[A-Za-z0-9._/-]+$")]


class AgencyCollection(ApiSchema):
    request_key: UUID
    payment_method: Literal["CASH", "CARD", "YAPE"]
    external_reference: Reference | None = None
    collected: Literal[True]

    @model_validator(mode="after")
    def reference_for_non_cash(self):
        if (self.payment_method == "CASH") != (self.external_reference is None):
            raise ValueError("Efectivo no utiliza referencia externa; tarjeta/Yape requieren código de operación.")
        return self


class InternalPrepaidCreate(ShipmentDetails):
    request_key: UUID
    sender_client_id: Annotated[int, Field(ge=1)]
    receiver_client_id: Annotated[int, Field(ge=1)]
    delivery_pin: PIN
    payment: AgencyCollection


class PaymentResponse(ApiResponseSchema):
    payment_id: int
    shipment_id: int
    payment_channel: Literal["AGENCY", "ONLINE"]
    payment_method: Literal["CASH", "CARD", "YAPE"]
    payer_client_id: int
    payment_provider: str | None
    external_reference: str | None
    amount: Decimal
    payment_status: Literal["PENDING", "APPROVED", "REJECTED"]
    result_code: str | None
    started_at: datetime
    completed_at: datetime | None


class PaymentLookup(ApiSchema):
    pre_registration_code: Annotated[str, Field(pattern=r"^P[A-F0-9]{14}$")]
    sender_document: DocumentInput


class OnlinePaymentInput(PaymentLookup):
    request_key: UUID
    payment_method: Literal["CARD", "YAPE"]
    provider_token: Annotated[SecretStr, Field(min_length=1, max_length=2048)]
    payment_method_id: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,30}$")]
    payer_email: Annotated[str, Field(min_length=3, max_length=100, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")]

    @model_validator(mode="after")
    def consistent_provider_method(self):
        if self.payment_method == "YAPE" and self.payment_method_id != "yape":
            raise ValueError("Yape requiere el identificador de proveedor yape.")
        if self.payment_method == "CARD" and self.payment_method_id not in {"visa", "master", "amex", "diners", "debvisa", "debmaster"}:
            raise ValueError("El medio de tarjeta no está habilitado.")
        return self


class PublicPaymentResponse(ApiResponseSchema):
    request_key: str
    payment_status: Literal["PENDING", "APPROVED", "REJECTED"]
    amount: Decimal
    currency: Literal["PEN"] = "PEN"
    shipment_code: str | None


class PaymentStatusInput(PaymentLookup):
    request_key: UUID


class PaymentContextResponse(ApiResponseSchema):
    amount: Decimal
    currency: Literal["PEN"] = "PEN"
    can_pay: bool
    pending_request_key: str | None


class PaymentOptionsResponse(ApiResponseSchema):
    enabled: bool
    public_key: str | None
    mode: Literal["SANDBOX"] = "SANDBOX"


class WebhookResponse(ApiResponseSchema):
    received: bool = True
