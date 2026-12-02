from uuid import uuid4
import pytest
from sqlalchemy import select,func
from app.core.database import get_session_factory
from app.modules.pickups.models import PickupEvent
from test_shipments import setup_shipments,create_internal_payload

pytestmark=pytest.mark.local_services


def test_pickup_idempotency_and_all_approved_transitions(real_client):
    client,headers,cargo=setup_shipments(real_client)
    people=create_internal_payload(client,headers,cargo)
    body=dict(requestKey=str(uuid4()),originAgencyId=cargo["originAgencyId"],requesterClientId=people["senderClientId"],pickupAddress="Dirección sintética de prueba")
    first=client.post("/api/v1/pickups",headers=headers,json=body)
    assert first.status_code==201 and first.json()["status"]=="REQUESTED"
    pid=first.json()["pickupId"]
    assert client.post("/api/v1/pickups",headers=headers,json=body).json()["pickupId"]==pid
    assert client.post("/api/v1/pickups",headers=headers,json={**body,"pickupAddress":"Otro lugar sintético"}).status_code==409
    assert client.post(f"/api/v1/pickups/{pid}/status",headers=headers,json=dict(expectedStatus="REQUESTED",status="COLLECTED")).status_code==409
    previous="REQUESTED"
    for target in ("ACCEPTED","EN_ROUTE","COLLECTED"):
        update=dict(expectedStatus=previous,status=target)
        assert client.post(f"/api/v1/pickups/{pid}/status",headers=headers,json=update).json()["status"]==target
        assert client.post(f"/api/v1/pickups/{pid}/status",headers=headers,json=update).status_code==200
        previous=target
    assert client.post(f"/api/v1/pickups/{pid}/status",headers=headers,json=dict(expectedStatus="COLLECTED",status="CANCELED",cancellationReason="CLIENT_CANCELLED")).status_code==409
    assert client.get("/api/v1/pickups").status_code==401
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(PickupEvent))==4
    second=client.post("/api/v1/pickups",headers=headers,json={**body,"requestKey":str(uuid4())}).json()["pickupId"]
    assert client.post(f"/api/v1/pickups/{second}/status",headers=headers,json=dict(expectedStatus="REQUESTED",status="CANCELED")).status_code==422
    assert client.post(f"/api/v1/pickups/{second}/status",headers=headers,json=dict(expectedStatus="REQUESTED",status="CANCELED",cancellationReason="CLIENT_CANCELLED")).status_code==200
    assert client.post(f"/api/v1/pickups/{second}/status",headers=headers,json=dict(expectedStatus="CANCELED",status="ACCEPTED")).status_code==409


def test_pickups_are_isolated_from_other_agencies(real_client):
    from test_agencies import identity,role_ids
    from test_identity import login
    client,headers,cargo=setup_shipments(real_client)
    people=create_internal_payload(client,headers,cargo)
    pickup=client.post("/api/v1/pickups",headers=headers,json=dict(requestKey=str(uuid4()),originAgencyId=cargo["originAgencyId"],
        requesterClientId=people["senderClientId"],pickupAddress="Punto sintético")).json()
    roles=role_ids(client,headers)
    secretary=identity("pickupreader")
    assert client.post(f"/api/v1/agencies/{cargo['destinationAgencyId']}/users",headers=headers,json={**secretary,"roleId":roles["SECRETARY"]}).status_code==201
    for permission in client.get("/api/v1/permissions",headers=headers).json():
        if permission["permissionName"] in {"PICKUPS_READ","PICKUPS_MANAGE"}:
            assert client.put(f"/api/v1/roles/{roles['SECRETARY']}/permissions/{permission['permissionId']}",headers=headers).status_code==200
    actor={"Authorization":f"Bearer {login(client,{k:secretary[k] for k in ('username','password')})}"}
    assert client.get("/api/v1/pickups",headers=actor).json()==[]
    assert client.post(f"/api/v1/pickups/{pickup['pickupId']}/status",headers=actor,json=dict(expectedStatus="REQUESTED",status="ACCEPTED")).status_code==404
