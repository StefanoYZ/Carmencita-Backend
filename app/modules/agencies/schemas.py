from pydantic import Field, field_validator

from app.modules.identity.schemas import ApiSchema, ApiResponseSchema, FullName, Password, Phone, RoleId, Username


class AgencyCreate(ApiSchema):
    district: str = Field(min_length=1, max_length=50)
    province: str | None = Field(default=None, max_length=50)
    department: str | None = Field(default=None, max_length=50)
    address: str | None = Field(default=None, max_length=100)
    phone: Phone

    @field_validator("district", "phone")
    @classmethod
    def require_text(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("El campo no puede estar vacío.")
        return value


class AgencyUpdate(ApiSchema):
    district: str | None = Field(default=None, min_length=1, max_length=50)
    province: str | None = Field(default=None, max_length=50)
    department: str | None = Field(default=None, max_length=50)
    address: str | None = Field(default=None, max_length=100)
    phone: Phone | None = None

    @field_validator("district", "phone")
    @classmethod
    def require_text_when_present(cls, value):
        if value is None or not value.strip():
            raise ValueError("El campo obligatorio no puede borrarse.")
        return " ".join(value.split())


class AgencyResponse(AgencyCreate, ApiResponseSchema):
    agency_id: int
    agency_code: str
    status: str
    administrator_user_id: int | None = None


class AgencyIdentityFields(ApiSchema):
    full_name: FullName
    phone: Phone

    @field_validator("full_name", "phone")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("El campo obligatorio no puede estar vacío.")
        return normalized


class AgencyAdminCreate(AgencyIdentityFields):
    username: Username
    password: Password


class AgencyUserCreate(AgencyIdentityFields):
    role_id: RoleId
    username: Username | None = None
    password: Password | None = None
