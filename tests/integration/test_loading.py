from uuid import uuid4
import pytest
from sqlalchemy import select
from app.core.database import get_session_factory
from app.modules.loading.models import Placement
from test_shipments import setup_shipments, create_internal_payload
from test_agencies import identity, role_ids
from test_payments import collection
from test_identity import login

pytestmark = pytest.mark.local_services


def setup_load(real_client):
    client, headers, cargo = setup_shipments(real_client)
    # Smaller, deliberately synthetic cargo; no external or productive data.
    cargo = {**cargo, "lengthCm":"10", "widthCm":"10", "heightCm":"10", "weightKg":"1"}
    payload = create_internal_payload(client, headers, cargo)
    registered = client.post("/api/v1/shipments/cash-on-delivery", headers=headers, json=payload)
    assert registered.status_code == 201
    roles = role_ids(client, headers)
    driver = identity("driver")
    created = client.post(f"/api/v1/agencies/{cargo['originAgencyId']}/users", headers=headers,
                          json={key:value for key,value in {**driver, "roleId": roles["DRIVER"]}.items() if key not in {"username","password"}})
    assert created.status_code == 201
    truck = client.post("/api/v1/trucks", headers=headers, json=dict(truckCode="TEST_TRUCK",name="Camión sintético",
        lengthCm="100",widthCm="100",heightCm="100",loadCapacityKg="100"))
    assert truck.status_code == 201
    order_payload = dict(requestKey=str(uuid4()),truckId=truck.json()["truckId"],driverUserId=created.json()["userId"],
                         originAgencyId=cargo["originAgencyId"],flowMode="TRAINING")
    order = client.post("/api/v1/load-orders", headers=headers, json=order_payload)
    assert order.status_code == 201
    return client, headers, registered.json(), order.json(), order_payload


def position(sid, **patch):
    return dict(shipmentId=sid,positionXCm="0",positionYCm="0",positionZCm="0",orientationCode="LWH", **patch)


def test_load_full_lifecycle_freezes_labels_and_integrates_delivery(real_client):
    client, headers, shipment, order, payload = setup_load(real_client)
    oid, sid = order["loadOrderId"], shipment["shipmentId"]
    assert client.post("/api/v1/load-orders", headers=headers, json=payload).json()["loadOrderId"] == oid
    assert client.post("/api/v1/load-orders", headers=headers, json={**payload,"requestKey":str(uuid4())}).status_code == 409
    assert client.post(f"/api/v1/load-orders/{oid}/shipments",headers=headers,json={"shipmentId":sid}).status_code == 200
    body = dict(expectedRevision=0,correctionContext="Acomodo humano sintético",placements=[position(sid)])
    invalid = {**body,"placements":[{**position(sid),"positionXCm":"99"}]}
    assert client.put(f"/api/v1/load-orders/{oid}/training-placements",headers=headers,json=invalid).status_code == 422
    plan = client.put(f"/api/v1/load-orders/{oid}/training-placements",headers=headers,json=body)
    assert plan.status_code == 200
    revision = plan.json()["currentRevision"]
    assert revision == 2
    confirmed = client.post(f"/api/v1/load-orders/{oid}/actions/confirm",headers=headers,json={"expectedRevision":revision})
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "LOADING"
    revision = confirmed.json()["currentRevision"]
    assert client.put(f"/api/v1/load-orders/{oid}/training-placements",headers=headers,json={**body,"expectedRevision":revision}).status_code == 409
    departed = client.post(f"/api/v1/load-orders/{oid}/actions/depart",headers=headers,json={"expectedRevision":revision})
    assert departed.status_code == 200 and departed.json()["status"] == "DEPARTED"
    assert client.get(f"/api/v1/shipments/{sid}",headers=headers).json()["shipmentStatus"] == "EN_TRANSITO"
    assert client.post(f"/api/v1/load-orders/{oid}/actions/complete",headers=headers,json={"expectedRevision":revision}).status_code == 409
    assert client.post(f"/api/v1/shipments/{sid}/arrive",headers=headers).status_code == 200
    assert client.post(f"/api/v1/shipments/{sid}/agency-payment",headers=headers,json=collection()).status_code == 201
    # A third party with PIN is allowed by the canonical delivery contract.
    delivery = client.post(f"/api/v1/shipments/{sid}/delivery",headers=headers,json={
        "shipmentCode":shipment["shipmentCode"],"receiverDni":"00999999","fullName":"Receptor sintético","phone":"000000001","deliveryPin":"1234",
    })
    assert delivery.status_code == 200
    assert client.post(f"/api/v1/load-orders/{oid}/actions/complete",headers=headers,json={"expectedRevision":revision}).json()["status"] == "COMPLETED"
    with get_session_factory()() as session:
        logs = list(session.scalars(select(Placement).order_by(Placement.placement_id)))
        assert [p.placement_status for p in logs] == ["REJECTED","VALIDATED","SELECTED"]
        assert logs[1].placement_source == "HUMAN_CORRECTION"


def test_load_rejects_unaccepted_recommendations_duplicate_positions_and_missing_plan(real_client):
    client, headers, shipment, order, payload = setup_load(real_client)
    assert client.post("/api/v1/load-orders",headers=headers,json={**payload,"requestKey":str(uuid4()),"flowMode":"RECOMMENDATION"}).status_code == 409
    oid, sid = order["loadOrderId"],shipment["shipmentId"]
    assert client.post(f"/api/v1/load-orders/{oid}/actions/confirm",headers=headers,json={"expectedRevision":0}).status_code == 409
    client.post(f"/api/v1/load-orders/{oid}/shipments",headers=headers,json={"shipmentId":sid})
    assert client.put(f"/api/v1/load-orders/{oid}/training-placements",headers=headers,json=dict(
        expectedRevision=0,correctionContext="No duplicar",placements=[position(sid),position(sid)],
    )).status_code == 409


def test_load_read_scope_and_read_only_secretary(real_client):
    client, headers, shipment, order, _ = setup_load(real_client)
    roles = role_ids(client, headers)
    readers = []
    for suffix, aid in (("origin", shipment["originAgencyId"]), ("dest", shipment["destinationAgencyId"])):
        person = identity("loadreader" + suffix)
        assert client.post(f"/api/v1/agencies/{aid}/users",headers=headers,json={**person,"roleId":roles["SECRETARY"]}).status_code == 201
        readers.append(person)
    for permission in client.get("/api/v1/permissions", headers=headers).json():
        if permission["permissionName"] == "LOAD_ORDERS_READ":
            assert client.put(f"/api/v1/roles/{roles['SECRETARY']}/permissions/{permission['permissionId']}", headers=headers).status_code == 200
    origin, destination = ({"Authorization": f"Bearer {login(client, {key:p[key] for key in ('username','password')})}"} for p in readers)
    oid = order["loadOrderId"]
    assert client.get(f"/api/v1/load-orders/{oid}",headers=origin).status_code == 200
    assert client.get(f"/api/v1/load-orders/{oid}",headers=destination).status_code == 404
    assert client.get("/api/v1/load-orders",headers=destination).json() == []
    assert client.post(f"/api/v1/load-orders/{oid}/shipments",headers=origin,json={"shipmentId":shipment["shipmentId"]}).status_code == 403
