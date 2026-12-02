import pytest
from pydantic import ValidationError

from app.modules.clients.schemas import ClientCreate, ClientUpdate, DocumentInput, valid_ruc


def test_document_normalization_and_supported_types():
    assert DocumentInput(documentType=" ce ", documentNumber=" ab12345 ").document_number == "AB12345"
    assert DocumentInput(documentType="DNI", documentNumber="00000001").document_number == "00000001"
    assert DocumentInput(documentType="PASAPORTE", documentNumber="AB123456").document_type == "PASAPORTE"
    # Construct a synthetic RUC with a valid check digit, not an operational taxpayer.
    ruc = next("2000000000" + str(digit) for digit in range(10) if valid_ruc("2000000000" + str(digit)))
    assert DocumentInput(documentType="RUC", documentNumber=ruc).document_number == ruc


@pytest.mark.parametrize("kind,number", [
    ("DNI", "123"), ("DNI", "１２３４５６７８"), ("RUC", "20000000002"),
    ("RUC", "00000000000"), ("CE", "a b c"), ("PASAPORTE", "<script>"),
])
def test_reject_invalid_documents(kind, number):
    with pytest.raises(ValidationError):
        DocumentInput(documentType=kind, documentNumber=number)


def test_client_contacts_are_required_and_document_is_immutable():
    payload = ClientCreate(
        documentType="DNI", documentNumber="00000001", fullName="  Cliente   sintético ",
        phone="+51 000000000", email=" TEST@EXAMPLE.INVALID ",
    )
    assert payload.full_name == "Cliente sintético"
    assert payload.email == "test@example.invalid"
    for field, invalid in (("fullName", " "), ("phone", ""), ("phone", "abc"), ("email", "not-an-email")):
        with pytest.raises(ValidationError):
            ClientUpdate(**{"fullName": "Prueba", "phone": "000000000", field: invalid})
    with pytest.raises(ValidationError):
        ClientUpdate(fullName="Prueba", phone="000000000", documentNumber="00000002")
