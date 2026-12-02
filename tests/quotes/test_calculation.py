from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.quotes.models import RouteTariff
from app.modules.quotes.schemas import QuoteInput
from app.modules.quotes.service import calculate


def cargo(**changes):
    return QuoteInput(**{
        "originAgencyId": 1, "destinationAgencyId": 2, "weightKg": "1", "lengthCm": "100",
        "widthCm": "100", "heightCm": "100", "fragility": "MEDIA", **changes,
    })


def test_quote_uses_decimal_additive_legacy_formula_with_consistent_tax():
    tariff = RouteTariff(
        tariff_id=7, version=2, base_rate=Decimal("10"), weight_rate=Decimal("2"),
        volume_rate=Decimal("20"), medium_surcharge=Decimal("5"), high_surcharge=Decimal("10"),
        igv_rate=Decimal("0.18"),
    )
    result = calculate(cargo(), tariff)
    assert result.volume_m3 == Decimal("1")
    assert (result.subtotal, result.igv, result.total) == (Decimal("37.00"), Decimal("6.66"), Decimal("43.66"))
    assert result.tariff_id == 7 and result.tariff_version == 2
    assert result.subtotal == result.base_rate + result.weight_cost + result.volume_cost + result.fragility_surcharge
    assert result.total == result.subtotal + result.igv


def test_line_items_round_half_up_before_tax():
    tariff = RouteTariff(
        tariff_id=1, version=1, base_rate=Decimal("0.01"), weight_rate=Decimal("0.05"),
        volume_rate=Decimal("0.00"), medium_surcharge=Decimal("0"), high_surcharge=Decimal("0"),
        igv_rate=Decimal("0.18"),
    )
    assert calculate(cargo(weightKg="0.10", fragility="BAJA"), tariff).weight_cost == Decimal("0.01")


@pytest.mark.parametrize("change", [
    {"weightKg": 0}, {"weightKg": "NaN"}, {"lengthCm": "Infinity"}, {"widthCm": -1},
    {"heightCm": "0.001"}, {"originAgencyId": 2}, {"lengthCm": 999, "widthCm": 999, "heightCm": 999},
    {"fragility": "unknown"}, {"total": 1},
])
def test_reject_invalid_physical_input_and_client_prices(change):
    with pytest.raises(ValidationError):
        cargo(**change)
