from app.modules.ml.models import Dataset
from app.core.database import get_session_factory
from test_identity import login
import pytest

pytestmark = pytest.mark.local_services


def test_ml_empty_environment_is_explicitly_unready(real_client):
    client, credentials = real_client
    headers = {"Authorization":f"Bearer {login(client,credentials)}"}
    assert client.get("/api/v1/ml/status",headers=headers).json() == {"datasets":[],"models":[],"evaluations":[]}
    assert client.post("/api/v1/ml/datasets",headers=headers).status_code == 409
    assert client.post("/api/v1/ml/evaluations/1/activate",headers=headers).status_code == 409
    assert client.get("/api/v1/ml/status").status_code == 401


def test_ml_native_pipeline_persists_inconclusive_and_blocks_activation(real_client,monkeypatch):
    from app.modules.ml.learning import digest
    from app.core.config import get_settings
    from app.modules.operations.models import ResourceMeasurement
    from sqlalchemy import select
    monkeypatch.setattr(get_settings(), "resource_metrics_enabled", True)
    monkeypatch.setattr(get_settings(), "codecarbon_enabled", False)
    client, credentials = real_client
    headers = {"Authorization":f"Bearer {login(client,credentials)}"}
    groups = [dict(groupKey=f"native-synthetic-{i}",
        truck=dict(length_cm="100",width_cm="100",height_cm="100",load_capacity_kg="100"),
        packages=[dict(shipment_id=1,length_cm="10",width_cm="10",height_cm="10",weight_kg="1",fragility="BAJA",base_orientation="LARGO_ANCHO")],
        positions=[dict(shipment_id=1,position_x_cm="0",position_y_cm="0",position_z_cm="0",orientation_code="LWH")]) for i in range(10)]
    content = {"schemaVersion":1,"groups":groups}
    version = "ds1-" + digest(content)
    # Explicit synthetic fixture, not a business dataset or acceptance evidence.
    with get_session_factory()() as session:
        session.add(Dataset(dataset_version=version,content=content,representative_reviewed=False))
        session.commit()
    trained = client.post(f"/api/v1/ml/datasets/{version}/train",headers=headers)
    assert trained.status_code == 200
    model = trained.json()["modelVersion"]
    def redundant_training(*args):
        raise AssertionError("An unchanged dataset/algorithm must reuse its model.")
    monkeypatch.setattr("app.modules.ml.learning.train", redundant_training)
    with monkeypatch.context() as cached:
        def redundant_profiling(*args,**kwargs):
            raise AssertionError("Reused models must not start trackers or persist a training profile.")
        cached.setattr("app.core.resource_metrics.operation_window", redundant_profiling)
        reused = client.post(f"/api/v1/ml/datasets/{version}/train",headers=headers)
    assert reused.status_code == 200 and reused.json() == trained.json()
    evaluated = client.post(f"/api/v1/ml/models/{model}/evaluate",headers=headers)
    assert evaluated.status_code == 200
    assert evaluated.json()["result"] == "INCONCLUSIVE"
    assert client.post(f"/api/v1/ml/evaluations/{evaluated.json()['evaluationId']}/activate",headers=headers).status_code == 409
    status = client.get("/api/v1/ml/status",headers=headers).json()
    assert "content" not in status["datasets"][0] and "parameters" not in status["models"][0]
    with get_session_factory()() as session:
        metrics = list(session.scalars(select(ResourceMeasurement)))
        assert len(metrics) == 2
        assert {m.operation for m in metrics} == {"ML_TRAIN","ML_EVALUATE"}
        assert all(m.energy_status == "NOT_MEASURED" and m.energy_kwh is None for m in metrics)
        assert all(m.wall_seconds >= 0 and m.process_cpu_seconds >= 0 for m in metrics)


def test_preparation_extracts_only_valid_numeric_labels_and_is_idempotent(real_client):
    import json
    from test_loading import setup_load, position
    client, headers, shipment, order, _ = setup_load(real_client)
    oid, sid = order["loadOrderId"],shipment["shipmentId"]
    assert client.post(f"/api/v1/load-orders/{oid}/shipments",headers=headers,json={"shipmentId":sid}).status_code == 200
    plan = client.put(f"/api/v1/load-orders/{oid}/training-placements",headers=headers,json=dict(
        expectedRevision=0,correctionContext="Contexto humano no exportado",placements=[position(sid)],
    )).json()
    assert client.post(f"/api/v1/load-orders/{oid}/actions/confirm",headers=headers,json={"expectedRevision":plan["currentRevision"]}).status_code == 200
    prepared = client.post("/api/v1/ml/datasets",headers=headers)
    assert prepared.status_code == 200 and prepared.json()["groupCount"] == 1
    assert client.post("/api/v1/ml/datasets",headers=headers).json() == prepared.json()
    with get_session_factory()() as session:
        snapshot = session.get(Dataset,prepared.json()["datasetVersion"]).content
        serialized = json.dumps(snapshot)
        for forbidden in ("phone","document","full_name","security_password","shipment_code","correction_context","user_id"):
            assert forbidden not in serialized
        assert shipment["shipmentCode"] not in serialized
