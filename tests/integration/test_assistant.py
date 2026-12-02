import pytest
from sqlalchemy import select,func
from app.core.database import get_session_factory
from app.modules.shipments.models import Shipment
from test_shipments import setup_shipments,public_payload

pytestmark=pytest.mark.local_services


def test_guidance_collects_missing_fields_and_never_creates_or_pays(real_client):
    client,_,cargo=setup_shipments(real_client)
    missing=client.post("/api/v1/public/assistant/guide",json={"intent":"QUOTE","draft":{}})
    assert missing.status_code==200 and missing.json()["ready"] is False
    assert "originAgencyId" in missing.json()["missingFields"]
    body=public_payload(cargo)
    guided=client.post("/api/v1/public/assistant/guide",json={"intent":"PREREGISTER","draft":body})
    assert guided.status_code==200 and guided.json()["ready"] is True
    assert guided.json()["classification"]=="INCONCLUSIVE" and guided.json()["providerStatus"]=="DISABLED"
    assert "deliveryPin" not in guided.json() and "sender" not in guided.json()
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(Shipment))==0
    invalid={**body,"contentType":"DOCUMENTOS","weightKg":"10"}
    blocked=client.post("/api/v1/public/assistant/guide",json={"intent":"PREREGISTER","draft":invalid})
    assert blocked.json()["ready"] is False
