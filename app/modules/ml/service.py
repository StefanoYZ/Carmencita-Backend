from datetime import UTC, datetime
import hashlib
import hmac
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from app.core.config import get_settings
from app.core.errors import AuthError
from app.core.resource_metrics import measured
from app.modules.loading import physics
from app.modules.loading.models import LoadOrder, Placement
from app.modules.loading import service as loading
from app.modules.ml import learning
from app.modules.ml.benchmark_schema import normalized_groups
from app.modules.ml.models import ActiveModel, Dataset, Evaluation, ModelVersion


def missing(message):
    raise AuthError("MODEL_NOT_READY", message, status_code=409)


def dataset_response(dataset):
    train, validation, testing = learning.split_groups(dataset.content["groups"])
    return dict(datasetVersion=dataset.dataset_version,groupCount=len(dataset.content["groups"]),
                trainingGroups=len(train),validationGroups=len(validation),testingGroups=len(testing),
                representativeReviewed=dataset.representative_reviewed,
                source=dataset.content.get("source", "HUMAN_CONFIRMED_ORDERS"))


def register_benchmark(session, payload):
    try:
        groups = normalized_groups(payload)
    except (ValueError, KeyError) as error:
        missing(str(error))
    content = dict(schemaVersion=2, source=payload.source, protocol=payload.protocol, groups=groups)
    version = "ds1-" + learning.digest(content)
    existing = session.get(Dataset, version)
    if existing is None:
        session.add(Dataset(dataset_version=version, content=content, representative_reviewed=False))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            if session.get(Dataset, version) is None:
                raise
    return dataset_response(session.get(Dataset, version))


@measured("ML_PREPARE")
def prepare(session):
    groups = []
    orders = list(session.scalars(select(LoadOrder).where(LoadOrder.status.in_(("LOADING","DEPARTED","COMPLETED"))).order_by(LoadOrder.load_order_id).limit(1000)))
    for order in orders:
        revision = session.scalar(select(func.max(Placement.revision)).where(
            Placement.load_order_id == order.load_order_id, Placement.placement_source == "HUMAN_CORRECTION", Placement.placement_status == "VALIDATED",
        ))
        if revision is None:
            continue
        labels = list(session.scalars(select(Placement).where(Placement.load_order_id == order.load_order_id,Placement.revision == revision)))
        cargo = loading.packages(session, order)
        if {p.shipment_id for p in labels} != {p.shipment_id for p in cargo}:
            continue
        truck = session.get(loading.Truck, order.truck_id)
        boxes = [physics.make_box(next(s for s in cargo if s.shipment_id == p.shipment_id), p) for p in labels]
        if physics.validate(truck, boxes):
            continue
        indices = {s.shipment_id:i+1 for i,s in enumerate(cargo)}
        group_key = hmac.new(get_settings().require_secure_secret_key().encode(), f"ml-group:{order.load_order_id}".encode(),hashlib.sha256).hexdigest()
        groups.append({
            "groupKey":group_key,
            "truck":{field:str(getattr(truck,field)) for field in ("length_cm","width_cm","height_cm","load_capacity_kg")},
            "packages":[dict(shipment_id=indices[s.shipment_id],base_orientation=s.base_orientation,fragility=s.fragility,
                **{field:str(getattr(s,field)) for field in ("length_cm","width_cm","height_cm","weight_kg")}) for s in cargo],
            "positions":[dict(shipment_id=indices[p.shipment_id],orientation_code=p.orientation_code,
                **{field:str(getattr(p,field)) for field in ("position_x_cm","position_y_cm","position_z_cm")}) for p in labels],
        })
    if not groups:
        missing("No existen correcciones humanas confirmadas y físicamente válidas para preparar datos.")
    content = {"schemaVersion":1,"groups":groups}
    version = "ds1-" + learning.digest(content)
    dataset = session.get(Dataset, version)
    if dataset is None:
        dataset = Dataset(dataset_version=version,content=content,representative_reviewed=False)
        session.add(dataset)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            dataset = session.get(Dataset,version)
            if dataset is None:
                raise
    return dataset_response(dataset)


def train(session, version):
    dataset = session.get(Dataset, version)
    if dataset is None:
        missing("No se encontró el conjunto preparado.")
    existing = session.scalar(select(ModelVersion).where(
        ModelVersion.dataset_version == version, ModelVersion.parameters["algorithm"].as_string() == learning.ALGORITHM,
    ).order_by(ModelVersion.model_version).limit(1))
    if existing is not None:
        return dict(modelVersion=existing.model_version,datasetVersion=version,algorithm=learning.ALGORITHM)
    return _train_new_model(session, dataset)


@measured("ML_TRAIN")
def _train_new_model(session, dataset):
    # A cache hit must not initialize an energy tracker or write a fake training
    # profile. Only the actual training/persistence window is instrumented.
    version = dataset.dataset_version
    try:
        parameters = learning.train(dataset.content["groups"])
    except ValueError as error:
        missing(str(error))
    model_version = "ml2-" + learning.digest({"dataset":version,"parameters":parameters})
    model = session.get(ModelVersion, model_version)
    if model is None:
        model = ModelVersion(model_version=model_version,dataset_version=version,parameters=parameters)
        session.add(model)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            if session.get(ModelVersion,model_version) is None:
                raise
    return dict(modelVersion=model_version,datasetVersion=version,algorithm=parameters["algorithm"])


@measured("ML_EVALUATE")
def evaluate(session, version):
    model = session.get(ModelVersion, version)
    if model is None:
        missing("No se encontró la versión entrenada.")
    dataset = session.scalar(select(Dataset).where(Dataset.dataset_version == model.dataset_version).with_for_update())
    try:
        reviewed = dataset.representative_reviewed and dataset.content.get("source") != "SYNTHETIC"
        count, metrics, result = learning.evaluate(model.parameters,dataset.content["groups"],representative_reviewed=reviewed)
    except ValueError as error:
        missing(str(error))
    if count == 0:
        missing("La evaluación no alcanzó a procesar ninguna orden de prueba.")
    evaluation = Evaluation(model_version=version,dataset_version=dataset.dataset_version,evaluated_at=datetime.now(UTC),
        evaluated_group_count=count,metrics=metrics,result=result,
        notes="Prueba independiente y comparaciones pareadas; no acredita superioridad frente a toda la aplicación legacy ni representatividad sin revisión humana.")
    session.add(evaluation)
    session.commit()
    return evaluation


def activate(session, eid):
    evaluation = session.get(Evaluation, eid)
    if evaluation is None or evaluation.result != "ACCEPTED":
        missing("Solo una evaluación aceptada permite habilitar recomendaciones o volver a una versión anterior.")
    active = session.get(ActiveModel, 1)
    if active is None:
        session.add(ActiveModel(slot=1,evaluation_id=eid))
    else:
        active.evaluation_id = eid
    session.commit()
    return dict(modelVersion=evaluation.model_version,evaluationId=eid)


def accepted_model(session):
    active = session.get(ActiveModel,1)
    evaluation = session.get(Evaluation,active.evaluation_id) if active else None
    if evaluation is None or evaluation.result != "ACCEPTED":
        missing("No existe un modelo aceptado y activado para recomendación operativa.")
    return session.get(ModelVersion,evaluation.model_version)


@measured("ML_RECOMMEND")
def recommend(session, actor, oid, payload):
    order = loading.scoped_order(session,actor,oid,lock=True)
    if order.status != "PLANNED" or order.flow_mode != "RECOMMENDATION" or order.current_revision != payload.expected_revision:
        missing("La recomendación exige una orden planificada de solo lectura con revisión vigente.")
    model = accepted_model(session)
    truck = loading.operational_resources(session,order)
    cargo = loading.packages(session,order)
    if not cargo:
        missing("Asocia los paquetes antes de solicitar una recomendación.")
    truck_data = {field:str(getattr(truck,field)) for field in ("length_cm","width_cm","height_cm","load_capacity_kg")}
    cargo_data = [dict(shipment_id=s.shipment_id,base_orientation=s.base_orientation,fragility=s.fragility,
        **{field:str(getattr(s,field)) for field in ("length_cm","width_cm","height_cm","weight_kg")}) for s in cargo]
    predictions = learning.predict(model.parameters,truck_data,cargo_data)
    revision = (session.scalar(select(func.max(Placement.revision)).where(Placement.load_order_id == oid)) or 0) + 1
    by_id = {s.shipment_id:s for s in cargo}
    boxes = [physics.make_box(by_id[p["shipment_id"]],learning.namespace(p)) for p in predictions]
    errors = physics.validate(truck,boxes)
    complete = not errors and len(predictions)==len(cargo)
    for box in boxes:
        session.add(Placement(load_order_id=oid,shipment_id=box.shipment_id,revision=revision,
            placement_source="MODEL_RECOMMENDATION",placement_status="VALIDATED" if complete else "PROPOSED",
            position_x_cm=box.x,position_y_cm=box.y,position_z_cm=box.z,oriented_length_cm=box.length,
            oriented_width_cm=box.width,oriented_height_cm=box.height,orientation_code=box.orientation_code,
            model_version=model.model_version,created_by_user_id=None))
    if complete:
        order.current_revision=revision
    session.commit()
    if not complete:
        missing("La versión aceptada no produjo un acomodo completo válido para esta carga; no se habilitó la salida.")
    return loading.response(session,order)
