import csv
from datetime import datetime
from io import StringIO
from zoneinfo import ZoneInfo
import pytest
from test_receipts import paid_shipment

pytestmark = pytest.mark.local_services


def test_report_uses_historical_totals_no_pii_and_explicit_bounds(real_client):
    client, headers, _ = paid_shipment(real_client)
    today = datetime.now(ZoneInfo("America/Lima")).date().isoformat()
    url = f"/api/v1/reports/operational.csv?fromDate={today}&toDate={today}"
    response = client.get(url,headers=headers)
    assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
    rows = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows)==2 and rows[1][0].startswith("L")
    assert rows[1][6] == rows[1][7]  # exactly the recorded approved amount
    assert "Persona sintética" not in response.text and "000000000" not in response.text
    assert client.get(url).status_code == 401
    assert client.get("/api/v1/reports/operational.csv?fromDate=2026-01-01&toDate=2026-03-01",headers=headers).status_code == 422
    assert client.get(url+"&status=ANULADA",headers=headers).content.decode("utf-8-sig").count("\n") == 1
