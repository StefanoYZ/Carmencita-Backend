"""Shipment-specific schema regressions."""
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.shipments.schemas import InternalShipmentCreate


def shipment_payload(**changes):
    return {
        "requestKey": str(uuid4()), "senderClientId": 1, "receiverClientId": 2,
        "originAgencyId": 1, "destinationAgencyId": 2, "weightKg": "1", "lengthCm": "30",
        "widthCm": "20", "heightCm": "10", "fragility": "BAJA", "contentType": "OTROS",
        "description": "Paquete sintético", "baseOrientation": "LARGO_ANCHO",
        "deliveryPin": "1234", "collectionMode": "DESTINATION", **changes,
    }


def test_shipment_normalizes_and_does_not_accept_browser_state_or_prices():
    result = InternalShipmentCreate(**shipment_payload(description="  Paquete   sintético "))
    assert result.description == "Paquete sintético"
    assert result.quote_input().weight_kg == result.weight_kg
    for changes in ({"shipmentStatus": "REGISTRADA"}, {"total": "1"}, {"shipmentCode": "L000000001"}, {"deliveryPin": "12345"}):
        with pytest.raises(ValidationError):
            InternalShipmentCreate(**shipment_payload(**changes))


def test_documents_weight_and_upright_base_are_validated():
    result = InternalShipmentCreate(**shipment_payload(contentType="DOCUMENTOS", description="Sobre de documentos"))
    assert result.base_orientation is None
    with pytest.raises(ValidationError):
        InternalShipmentCreate(**shipment_payload(contentType="DOCUMENTOS", weightKg="2"))
    with pytest.raises(ValidationError):
        InternalShipmentCreate(**shipment_payload(baseOrientation=None))
    with pytest.raises(ValidationError):
        InternalShipmentCreate(**shipment_payload(contentType="ELECTRODOMESTICOS", lengthCm="100", heightCm="10"))
