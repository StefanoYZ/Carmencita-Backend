from datetime import datetime
from typing import Annotated
from fastapi import APIRouter, Depends, Path
from pydantic import Field
from sqlalchemy import select
from app.core.database import DbSession
from app.core.schemas import ApiSchema, ApiResponseSchema
from app.modules.identity.dependencies import require_permission
from app.modules.ml import service
from app.modules.ml.benchmark_schema import BenchmarkInput
from app.modules.ml.models import Dataset, Evaluation, ModelVersion

router = APIRouter(prefix="/ml",tags=["Entrenamiento y evaluación"])
Read = Annotated[object,Depends(require_permission("ML_READ"))]
Manage = Annotated[object,Depends(require_permission("ML_MANAGE"))]
Version = Annotated[str,Path(pattern=r"^(ds1|nn1|ml2)-[a-f0-9]{64}$")]


class EvaluationResponse(ApiResponseSchema):
    evaluation_id: int
    model_version: str
    dataset_version: str
    evaluated_at: datetime
    evaluated_group_count: int
    metrics: dict
    result: str
    notes: str | None


class Review(ApiSchema):
    representativeness_confirmed: bool
    methodology_note: Annotated[str,Field(min_length=30,max_length=500)]


@router.get("/status",summary="Consultar versiones y evaluaciones")
def status(session: DbSession, actor: Read):
    return dict(datasets=[service.dataset_response(d) for d in session.scalars(select(Dataset).order_by(Dataset.created_at.desc()).limit(50))],
        models=[dict(modelVersion=m.model_version,datasetVersion=m.dataset_version,algorithm=m.parameters.get("algorithm")) for m in session.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc()).limit(50))],
        evaluations=[EvaluationResponse.model_validate(e).model_dump(mode="json",by_alias=True) for e in session.scalars(select(Evaluation).order_by(Evaluation.evaluation_id.desc()).limit(100))])


@router.post("/datasets",summary="Preparar datos humanos válidos")
def prepare(session: DbSession, actor: Manage):
    return service.prepare(session)


@router.post("/benchmarks", summary="Registrar comparación manual anonimizada")
def benchmark(payload: BenchmarkInput, session: DbSession, actor: Manage):
    return service.register_benchmark(session, payload)


@router.post("/datasets/{version}/review",summary="Documentar representatividad del conjunto")
def review(version: Version, payload: Review, session: DbSession, actor: Manage):
    dataset = session.scalar(select(Dataset).where(Dataset.dataset_version == version).with_for_update())
    if dataset is None:
        service.missing("No existe ese conjunto.")
    if payload.representativeness_confirmed and dataset.content.get("source") == "SYNTHETIC":
        service.missing("Un conjunto sintético no puede certificarse como representativo real.")
    if session.scalar(select(Evaluation.evaluation_id).where(Evaluation.dataset_version == version).limit(1)):
        service.missing("La revisión ya forma parte de evaluaciones inmutables; prepara otro conjunto tras nuevas etiquetas.")
    dataset.representative_reviewed = payload.representativeness_confirmed
    dataset.review_note = payload.methodology_note
    dataset.reviewed_by_user_id = actor.user_id
    session.commit()
    return service.dataset_response(dataset)


@router.post("/datasets/{version}/train",summary="Entrenar versión supervisada identificable")
def train(version: Version, session: DbSession, actor: Manage):
    return service.train(session,version)


@router.post("/models/{version}/evaluate",response_model=EvaluationResponse,summary="Evaluar contra referencia manual")
def evaluate(version: Version, session: DbSession, actor: Manage):
    return service.evaluate(session,version)


@router.post("/evaluations/{evaluation_id}/activate",summary="Activar evaluación aceptada explícitamente")
def activate(evaluation_id: Annotated[int,Path(ge=1)], session: DbSession, actor: Manage):
    return service.activate(session,evaluation_id)
