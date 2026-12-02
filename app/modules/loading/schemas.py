from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID
from pydantic import Field
from app.core.schemas import ApiSchema, ApiResponseSchema

Positive = Annotated[Decimal, Field(gt=0, le=100000, max_digits=10, decimal_places=2)]
Coordinate = Annotated[Decimal, Field(ge=0, le=100000, max_digits=10, decimal_places=2)]


class TruckCreate(ApiSchema):
    truck_code: Annotated[str, Field(pattern=r"^[A-Z0-9_-]{1,20}$")]
    name: Annotated[str, Field(min_length=1, max_length=100)]
    length_cm: Positive
    width_cm: Positive
    height_cm: Positive
    load_capacity_kg: Positive
    status: Literal["ACTIVO", "INACTIVO", "MANTENIMIENTO"] = "ACTIVO"


class TruckResponse(ApiResponseSchema):
    truck_id: int
    truck_code: str
    name: str
    length_cm: Decimal
    width_cm: Decimal
    height_cm: Decimal
    load_capacity_kg: Decimal
    status: str


class OrderCreate(ApiSchema):
    request_key: UUID
    truck_id: Annotated[int, Field(ge=1)]
    driver_user_id: Annotated[int, Field(ge=1)]
    origin_agency_id: Annotated[int, Field(ge=1)]
    flow_mode: Literal["TRAINING", "RECOMMENDATION"] = "TRAINING"


class AssociateShipment(ApiSchema):
    shipment_id: Annotated[int, Field(ge=1)]


class PlacementInput(ApiSchema):
    shipment_id: Annotated[int, Field(ge=1)]
    position_x_cm: Coordinate
    position_y_cm: Coordinate
    position_z_cm: Coordinate
    orientation_code: Literal["LWH", "WLH", "LHW", "HLW", "WHL", "HWL"]


class RevisionInput(ApiSchema):
    expected_revision: Annotated[int, Field(ge=0)]


class TrainingInput(RevisionInput):
    correction_context: Annotated[str, Field(min_length=3, max_length=255)]
    placements: Annotated[list[PlacementInput], Field(min_length=1, max_length=100)]


class PlacementResponse(ApiResponseSchema):
    shipment_id: int
    position_x_cm: Decimal
    position_y_cm: Decimal
    position_z_cm: Decimal
    orientation_code: str
    oriented_length_cm: Decimal
    oriented_width_cm: Decimal
    oriented_height_cm: Decimal


class LoadPackage(ApiResponseSchema):
    shipment_id: int
    shipment_code: str
    length_cm: Decimal
    width_cm: Decimal
    height_cm: Decimal
    weight_kg: Decimal
    fragility: str
    base_orientation: str | None


class OrderResponse(ApiResponseSchema):
    load_order_id: int
    load_order_code: str
    truck_id: int
    driver_user_id: int
    origin_agency_id: int
    status: str
    flow_mode: str
    current_revision: int
    truck: TruckResponse
    packages: list[LoadPackage]
    placements: list[PlacementResponse]
    total_weight_kg: Decimal
    volume_utilization: Decimal
