import json
import re
import unicodedata
from typing import Literal
import httpx
from pydantic import BaseModel,ConfigDict
from app.core.config import get_settings

TERMS=frozenset({"documento","documentos","ropa","libro","libros","alimento","alimentos","fruta","medicina","medicamentos",
                "refrigerador","lavadora","microondas","licuadora","vidrio","platos","electrodomestico","electrodomesticos"})
ALLOWED=frozenset({"category","fragility","weightKg","lengthCm","widthCm","heightCm","baseOrientation","semanticTerms"})


def safe_payload(cargo):
    text=unicodedata.normalize("NFKD",cargo.description.casefold()).encode("ascii","ignore").decode()
    # Never send arbitrary free text. Only canonical dictionary terms can leave.
    terms=sorted(set(re.findall(r"[a-z]+",text))&TERMS)
    payload=dict(category=cargo.content_type,fragility=cargo.fragility,weightKg=str(cargo.weight_kg),
        lengthCm=str(cargo.length_cm),widthCm=str(cargo.width_cm),heightCm=str(cargo.height_cm),
        baseOrientation=cargo.base_orientation,semanticTerms=terms)
    if set(payload)!=ALLOWED or any(term not in TERMS for term in payload["semanticTerms"]):
        raise ValueError("Invalid semantic allowlist")
    return payload


class Classification(BaseModel):
    model_config=ConfigDict(extra="forbid")
    classification: Literal["COHERENT","INCOHERENT","INCONCLUSIVE"]


class GroqProvider:
    def __init__(self,settings,*,transport=None):
        self.settings,self.transport=settings,transport

    async def classify(self,cargo):
        config=self.settings
        if not config.groq_enabled or not config.groq_api_key:
            return "INCONCLUSIVE","DISABLED"
        payload=safe_payload(cargo)  # Validate the allowlist immediately before EVERY request.
        try:
            async with httpx.AsyncClient(transport=self.transport,timeout=3,follow_redirects=False) as client:
                response=await client.post("https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization":f"Bearer {config.groq_api_key.get_secret_value()}"},
                    json={"model":config.groq_model,"temperature":0,"max_tokens":100,
                          "response_format":{"type":"json_object"},"messages":[
                              {"role":"system","content":'Classify package category coherence. Return only {"classification":"COHERENT"|"INCOHERENT"|"INCONCLUSIVE"}. No authority to create, price, pay or approve shipments.'},
                              {"role":"user","content":json.dumps(payload,separators=(",",":"))},
                          ]})
            response.raise_for_status()
            if len(response.content)>100_000:
                raise ValueError("Oversized classification")
            parsed=Classification.model_validate_json(response.json()["choices"][0]["message"]["content"])
            return parsed.classification,"GROQ"
        except (httpx.HTTPError,ValueError,KeyError,IndexError,TypeError):
            return "INCONCLUSIVE","UNAVAILABLE"


def get_groq_provider():
    return GroqProvider(get_settings())
