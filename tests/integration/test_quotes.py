from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.main import app
from app.modules.quotes.models import RouteTariff
from test_agencies import agency, identity
from test_identity import login

pytestmark = pytest.mark.local_services


def active_agency(client, headers, district):
    target = agency(client, headers, district)
    assert client.post(f"/api/v1/agencies/{target}/agency-admin", headers=headers, json=identity("tariffadmin")).status_code == 201
    assert client.post(f"/api/v1/agencies/{target}/activate", headers=headers).status_code == 200
    return target


def setup_route(client, headers):
    origin = active_agency(client, headers, "Origen sintético")
    destination = active_agency(client, headers, "Destino sintético")
    tariff = {
        "originAgencyId": origin, "destinationAgencyId": destination,
        "baseRate": "10", "weightRate": "2", "volumeRate": "20",
        "mediumSurcharge": "5", "highSurcharge": "10", "igvRate": "0.18",
    }
    cargo = {
        "originAgencyId": origin, "destinationAgencyId": destination,
        "weightKg": "1", "lengthCm": "100", "widthCm": "100", "heightCm": "100", "fragility": "MEDIA",
    }
    return tariff, cargo


def test_quotes_require_configured_direction_and_active_agencies(real_client):
    client, credentials = real_client
    headers = {"Authorization": f"Bearer {login(client, credentials)}"}
    tariff, cargo = setup_route(client, headers)
    assert client.post("/api/v1/quotes", headers=headers, json=cargo).status_code == 409
    configured = client.post("/api/v1/tariffs", headers=headers, json=tariff)
    assert configured.status_code == 201
    result = client.post("/api/v1/quotes", headers=headers, json=cargo)
    assert result.status_code == 200
    assert Decimal(result.json()["total"]) == Decimal("43.66")
    assert client.post("/api/v1/public/quotes", json=cargo).json() == result.json()
    assert client.post("/api/v1/quotes", json=cargo).status_code == 401
    reverse = {**cargo, "originAgencyId": cargo["destinationAgencyId"], "destinationAgencyId": cargo["originAgencyId"]}
    assert client.post("/api/v1/public/quotes", json=reverse).status_code == 409
    assert client.post(f"/api/v1/agencies/{cargo['destinationAgencyId']}/deactivate", headers=headers).status_code == 200
    assert client.post("/api/v1/public/quotes", json=cargo).status_code == 409


def test_tariff_versions_remain_immutable_and_one_active_under_concurrency(real_client):
    client, credentials = real_client
    headers = {"Authorization": f"Bearer {login(client, credentials)}"}
    tariff, cargo = setup_route(client, headers)
    first = client.post("/api/v1/tariffs", headers=headers, json=tariff)
    assert first.status_code == 201

    def configure(index):
        with TestClient(app, base_url="http://localhost") as worker:
            result = worker.post("/api/v1/tariffs", headers=headers, json={**tariff, "baseRate": str(20 + index)})
            assert result.status_code == 201
            return result.json()["version"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sorted(pool.map(configure, range(3))) == [2, 3, 4]
    with get_session_factory()() as session:
        all_tariffs = list(session.scalars(select(RouteTariff).order_by(RouteTariff.version)))
        assert len(all_tariffs) == 4
        assert all_tariffs[0].base_rate == Decimal("10")
        assert [item.version for item in all_tariffs if item.is_active] == [4]


def test_public_quote_limit_is_atomic_and_returns_retry_after(real_client, monkeypatch):
    client, credentials = real_client
    settings = get_settings()
    monkeypatch.setattr(settings, "public_quote_limit", 3)

    def request(_):
        with TestClient(app, base_url="http://localhost") as worker:
            return worker.get("/api/v1/public/destinations")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(request, range(6)))
    assert sorted(item.status_code for item in results) == [200, 200, 200, 429, 429, 429]
    assert all(1 <= int(item.headers["Retry-After"]) <= 60 for item in results if item.status_code == 429)
