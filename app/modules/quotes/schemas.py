from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.core.schemas import ApiResponseSchema, ApiSchema

Money = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2, allow_inf_nan=False)]
Dimension = Annotated[Decimal, Field(gt=0, max_digits=5, decimal_places=2, allow_inf_nan=False)]
Weight = Annotated[Decimal, Field(gt=0, max_digits=6, decimal_places=2, allow_inf_nan=False)]
AgencyId = Annotated[int, Field(ge=1, le=32767)]


class RouteInput(ApiSchema):
    origin_agency_id: AgencyId
    destination_agency_id: AgencyId

    @model_validator(mode="after")
    def require_different_agencies(self):
        if self.origin_agency_id == self.destination_agency_id:
            raise ValueError("Selecciona agencias de origen y destino diferentes.")
        return self


class CargoInput(ApiSchema):
    weight_kg: Weight
    length_cm: Dimension
    width_cm: Dimension
    height_cm: Dimension
    fragility: Literal["BAJA", "MEDIA", "ALTA"]

    @model_validator(mode="after")
    def validate_volume(self):
        if self.length_cm * self.width_cm * self.height_cm > Decimal("99999999.99"):
            raise ValueError("El volumen excede el límite operativo.")
        return self


class QuoteInput(RouteInput, CargoInput):
    pass


class TariffCreate(RouteInput):
    base_rate: Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2, allow_inf_nan=False)]
    weight_rate: Money
    volume_rate: Money
    medium_surcharge: Money
    high_surcharge: Money
    igv_rate: Annotated[Decimal, Field(ge=0, le=1, max_digits=5, decimal_places=4, allow_inf_nan=False)]

    @model_validator(mode="after")
    def ordered_surcharges(self):
        if self.high_surcharge < self.medium_surcharge:
            raise ValueError("El recargo de fragilidad alta no puede ser menor al medio.")
        return self


class TariffResponse(ApiResponseSchema):
    tariff_id: int
    origin_agency_id: int
    destination_agency_id: int
    version: int
    base_rate: Decimal
    weight_rate: Decimal
    volume_rate: Decimal
    medium_surcharge: Decimal
    high_surcharge: Decimal
    igv_rate: Decimal
    is_active: bool


class QuoteResponse(ApiResponseSchema):
    tariff_id: int
    tariff_version: int
    origin_agency_id: int
    destination_agency_id: int
    base_rate: Decimal
    weight_cost: Decimal
    volume_m3: Decimal
    volume_cost: Decimal
    fragility_surcharge: Decimal
    subtotal: Decimal
    igv_rate: Decimal
    igv: Decimal
    total: Decimal
    currency: Literal["PEN"] = "PEN"
