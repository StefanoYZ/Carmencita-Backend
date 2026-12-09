import base64
from io import BytesIO
import zipfile

import pytest
from app.core.config import Settings
from app.core.errors import AuthError
from app.modules.receipts.provider import LycetBetaProvider
from app.core.artifacts import LocalArtifactStore, verified_bytes


def cdr(xml):
    content = BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("cdr.xml", xml)
    return base64.b64encode(content.getvalue()).decode()


@pytest.mark.parametrize("document", [
    "<ApplicationResponse><ResponseCode>9999</ResponseCode></ApplicationResponse>",
    '<!DOCTYPE x [<!ENTITY x "unsafe">]><ApplicationResponse><ResponseCode>0</ResponseCode></ApplicationResponse>',
    "<not-a-cdr/>",
])
def test_http_success_is_not_enough_for_receipt_acceptance(document):
    with pytest.raises(AuthError):
        LycetBetaProvider(Settings(_env_file=None)).parse({"sunatResponse": {"cdrResponse": {"code": "0"}, "cdrZip": cdr(document)}})


def test_artifact_store_uses_opaque_keys_checks_hash_and_rejects_paths(tmp_path):
    import hashlib
    store = LocalArtifactStore(tmp_path)
    key = store.put(b"synthetic document", "application/xml")
    assert len(key) == 64
    assert verified_bytes(store, key, hashlib.sha256(b"synthetic document").hexdigest()) == b"synthetic document"
    with pytest.raises(AuthError):
        store.get("../private-file")
    (tmp_path / key).write_bytes(b"tampered")
    with pytest.raises(AuthError):
        verified_bytes(store, key, hashlib.sha256(b"synthetic document").hexdigest())


def test_accepted_cdr_for_a_different_document_cannot_mark_this_receipt_issued():
    expected={"serie":"B001","correlativo":"1","company":{"ruc":"synthetic-issuer"}}
    document="<ApplicationResponse><ReceiverParty><PartyIdentification><ID>synthetic-issuer</ID></PartyIdentification></ReceiverParty><DocumentResponse><Response><ResponseCode>0</ResponseCode></Response><DocumentReference><ID>B001-99</ID></DocumentReference></DocumentResponse></ApplicationResponse>"
    with pytest.raises(AuthError):
        LycetBetaProvider(Settings(_env_file=None)).parse({"sunatResponse":{"cdrResponse":{"code":"0"},"cdrZip":cdr(document)}},expected_payload=expected)
