import json
from typing import Annotated,Literal
from fastapi import APIRouter,Depends,Request
from pydantic import Field,ValidationError,model_validator
from app.core.database import DbSession
from app.core.schemas import ApiSchema,ApiResponseSchema
from app.core.public_limits import enforce_public_limit
from app.modules.assistant.provider import get_groq_provider
from app.modules.quotes.schemas import QuoteInput,QuoteResponse
from app.modules.quotes.service import quote
from app.modules.shipments.schemas import PublicPreRegistration,ShipmentDetails

router=APIRouter(tags=["Asistente"])


class GuideInput(ApiSchema):
    intent: Literal["QUOTE","PREREGISTER"]
    draft: dict=Field(default_factory=dict,max_length=25)

    @model_validator(mode="after")
    def approved_fields(self):
        model=QuoteInput if self.intent=="QUOTE" else PublicPreRegistration
        allowed={field.alias or name for name,field in model.model_fields.items()}
        if set(self.draft)-allowed or len(json.dumps(self.draft))>5000:
            raise ValueError("El borrador solo admite campos del flujo seleccionado y tamaño acotado.")
        return self


class GuideResponse(ApiResponseSchema):
    ready: bool
    missing_fields: list[str]
    message: str
    classification: Literal["COHERENT","INCOHERENT","INCONCLUSIVE"]="INCONCLUSIVE"
    provider_status: str="NOT_REQUESTED"
    quote: QuoteResponse | None=None


async def quota(request: Request):
    await enforce_public_limit(request,"assistant",limit=30,window=60)


@router.post("/public/assistant/guide",response_model=GuideResponse,summary="Guiar datos sin acciones",dependencies=[Depends(quota)])
async def guide(payload: GuideInput,session: DbSession,provider: Annotated[object,Depends(get_groq_provider)]):
    model=QuoteInput if payload.intent=="QUOTE" else PublicPreRegistration
    draft={key:value for key,value in payload.draft.items() if value not in ("",None) and not (key.endswith("AgencyId") and value==0)}
    try:
        validated=model.model_validate(draft)
    except ValidationError as error:
        fields=list(dict.fromkeys(".".join(map(str,e["loc"])) or "package" for e in error.errors()))
        return GuideResponse(ready=False,missing_fields=fields,
            message="Completa o corrige primero: "+fields[0]+". La validación determinista no permite confirmar datos inválidos.")
    calculated=quote(session,validated)
    classification,provider_status="INCONCLUSIVE","NOT_REQUESTED"
    if payload.intent=="PREREGISTER":
        cargo=ShipmentDetails.model_validate(validated.model_dump(include=set(ShipmentDetails.model_fields),by_alias=True))
        classification,provider_status=await provider.classify(cargo)
    advisory=" Revisa la categoría y la descripción; la observación semántica es orientativa." if classification=="INCOHERENT" else ""
    return GuideResponse(ready=True,missing_fields=[],quote=calculated,classification=classification,provider_status=provider_status,
        message="Datos obligatorios válidos. Revisa el resumen y confirma tú la operación; el asistente no registra ni cobra."+advisory)
