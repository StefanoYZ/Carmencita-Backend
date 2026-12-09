import pytest
from pydantic import ValidationError
from app.core.environmental import Inventory, calculate


def payload(**extra):
    return {"components":[{"name":"backend","energyKwh":"2","physicalGridGco2PerKwh":"300","energySource":"MODEL"}],
            "functionalUnit":"delivered_shipment","functionalUnits":10,**extra}


def test_partial_inventory_is_not_a_complete_sci_or_a_measurement():
    report = calculate(Inventory.model_validate(payload()))
    assert report["operationalGco2PerUnit"] == "60"
    assert report["sciGco2PerUnit"] is None
    assert report["hasModeledEnergy"] and report["offsetsAndAvoidedEmissionsIncluded"] is False
    assert report["validatedInventory"]["components"][0]["energyKwh"] == "2"


def test_complete_calculation_requires_explicit_embodied_boundary_and_units():
    report = calculate(Inventory.model_validate(payload(boundaryComplete=True,functionalUnitsVerified=True,embodiedGco2="100")))
    assert report["sciGco2PerUnit"] == "70"
    assert report["status"] == "CALCULATED_FROM_SUPPLIED_INPUTS_NOT_CERTIFICATION"


@pytest.mark.parametrize("changes",[{"functionalUnits":0},{"embodiedGco2":"-1"},{"paperOffsets":"1000"}])
def test_invalid_denominators_and_external_offsets_are_rejected(changes):
    with pytest.raises(ValidationError):
        Inventory.model_validate(payload(**changes))


def test_duplicate_components_do_not_double_count_energy():
    body = payload()
    body["components"] *= 2
    with pytest.raises(ValueError):
        calculate(Inventory.model_validate(body))


def test_inventory_cli_redacts_invalid_private_input(monkeypatch,tmp_path,capsys):
    from scripts.green_report import main
    path = tmp_path / "invalid.json"
    path.write_text('{"privateName":"SYNTHETIC-SENSITIVE-TEXT"}')
    monkeypatch.setattr("sys.argv", ["green_report","inventory","--input",str(path)])
    with pytest.raises(SystemExit) as error:
        main()
    assert "SYNTHETIC-SENSITIVE-TEXT" not in str(error.value)
    captured = capsys.readouterr()
    assert "SYNTHETIC-SENSITIVE-TEXT" not in captured.out + captured.err
