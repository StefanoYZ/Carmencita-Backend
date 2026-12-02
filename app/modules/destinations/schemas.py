from app.core.schemas import ApiResponseSchema


class DestinationResponse(ApiResponseSchema):
    agency_id: int
    agency_code: str
    district: str
    province: str | None
    department: str | None
