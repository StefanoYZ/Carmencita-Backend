from datetime import datetime
from decimal import Decimal
from typing import Annotated,Literal
from uuid import UUID
from pydantic import Field,field_validator,model_validator
from app.core.schemas import ApiSchema,ApiResponseSchema
from app.modules.clients.schemas import DocumentInput
from app.modules.tracking.schemas import ShipmentCode

ClaimStatus=Literal["RECIBIDO","EN_ATENCION","ESPERA_EVIDENCIA","RESUELTO","CERRADO"]


class ClaimCreate(ApiSchema):
    request_key: UUID
    shipment_code: ShipmentCode
    claimant_role: Literal["SENDER","RECIPIENT"]="SENDER"
    claimant_document: DocumentInput
    category_code: Literal["DANIO","PERDIDA","RETRASO","SERVICIO","OTRO"]
    description: Annotated[str,Field(min_length=10,max_length=4000)]
    requested_solution: Annotated[str | None,Field(max_length=2000)]=None
    privacy_accepted: Literal[True]
    privacy_notice_version: Literal["2026-12-02"]

    @field_validator("description","requested_solution")
    @classmethod
    def meaningful_description(cls,value,info):
        if value is None:return None
        value=value.strip()
        if info.field_name=="description" and len(value)<10:
            raise ValueError("Describe el reclamo con al menos diez caracteres de contenido.")
        return value or None


class PublicClaimSummary(ApiResponseSchema):
    case_code: str
    created_at: datetime
    public_status: str


class PublicClaimCreated(PublicClaimSummary):
    upload_token: str=Field(repr=False)
    upload_token_expires_at: datetime


class PublicLookup(ApiSchema):
    case_code: Annotated[str | None,Field(pattern=r"^CL[A-F0-9]{24}$")]=None
    document: DocumentInput | None=None

    @model_validator(mode="after")
    def one_lookup(self):
        if (self.case_code is None)==(self.document is None):
            raise ValueError("Usa documento o código de caso, no ambos.")
        return self


class PublicAccess(ApiSchema):
    case_code: Annotated[str,Field(pattern=r"^CL[A-F0-9]{24}$")]
    claimant_document: DocumentInput


class Attention(ApiSchema):
    internal_note: Annotated[str,Field(min_length=3,max_length=1000)]

    @field_validator("internal_note")
    @classmethod
    def meaningful_note(cls,value):
        value=value.strip()
        if len(value)<3:raise ValueError("Indica la atención registrada.")
        return value


class StatusChange(ApiSchema):
    expected_status: ClaimStatus
    status: ClaimStatus


class ResolutionCreate(ApiSchema):
    request_key: UUID
    resolution_type: Literal["MONETARY","NON_MONETARY"]
    description: Annotated[str,Field(min_length=3,max_length=2000)]
    amount: Annotated[Decimal | None,Field(gt=0,max_digits=10,decimal_places=2)]=None
    currency: Literal["PEN"] | None=None
    payment_method: Literal["CASH","CARD","YAPE","TRANSFER"] | None=None
    payment_reference: Annotated[str | None,Field(pattern=r"^[A-Za-z0-9./_-]{1,100}$")]=None

    @field_validator("description")
    @classmethod
    def meaningful_solution(cls,value):
        value=value.strip()
        if len(value)<3:raise ValueError("Describe la solución propuesta.")
        return value

    @model_validator(mode="after")
    def compensation(self):
        values=(self.amount,self.currency,self.payment_method,self.payment_reference)
        if self.resolution_type=="MONETARY" and any(v is None for v in values):
            raise ValueError("Compensación monetaria requiere importe, PEN, medio y referencia de operación.")
        if self.resolution_type=="NON_MONETARY" and any(v is not None for v in values):
            raise ValueError("Resolución no monetaria no admite datos de pago.")
        return self


class Verification(ApiSchema):
    verified: bool


class ResolutionResponse(ApiResponseSchema):
    resolution_id: int
    resolution_type: str
    description: str
    amount: Decimal | None
    currency: str | None
    payment_method: str | None
    payment_reference: str | None
    verification_status: str
    recorded_by_user_id: int
    verified_by_user_id: int | None
    verified_at: datetime | None


class AttachmentResponse(ApiResponseSchema):
    attachment_id: int
    resolution_id: int | None
    attachment_purpose: str
    file_name: str
    content_type: str
    file_size_bytes: int
    created_at: datetime


class ClaimEventResponse(ApiResponseSchema):
    claim_event_id: int
    event_type: str
    actor_user_id: int | None
    internal_note: str | None
    occurred_at: datetime


class ClaimResponse(ApiResponseSchema):
    claim_id: int
    case_code: str
    shipment_id: int
    handling_agency_id: int
    claimant_client_id: int
    claimant_role: str
    source: str
    category_code: str
    description: str
    requested_solution: str | None
    status: ClaimStatus
    response_due_at: datetime
    first_attended_at: datetime | None
    created_at: datetime
    closed_at: datetime | None
    overdue: bool
    resolutions: list[ResolutionResponse]
    attachments: list[AttachmentResponse]
    events: list[ClaimEventResponse]
