from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import field_validator
from app.core.schemas import ApiSchema, ApiResponseSchema


class ReceiptCreate(ApiSchema):
    request_key: UUID
    receipt_type: Literal["BOLETA", "FACTURA"]


class ReceiptResponse(ApiResponseSchema):
    receipt_id: int
    payment_id: int
    receipt_type: Literal["BOLETA", "FACTURA"]
    series: str | None
    number: int | None
    receipt_status: Literal["PENDING", "ISSUED", "OBSERVED", "REJECTED"]
    total_amount: Decimal
    currency: str
    issued_at: datetime | None
    provider_status_code: str | None
    provider_message: str | None
    environment: Literal["BETA"] = "BETA"
    files: list[str]

    @field_validator("issued_at")
    @classmethod
    def utc_timestamp(cls, value):
        return value.astimezone(UTC) if value is not None else None
