import pytest
from app.modules.reports.service import safe_cell


@pytest.mark.parametrize("value",["=1+1"," +SUM(A1)","@value","-1+2","\t=cmd","line\n=cmd"])
def test_csv_cells_cannot_start_spreadsheet_formulas(value):
    assert safe_cell(value).startswith("'")


def test_normal_code_and_money_are_not_changed():
    assert safe_cell("L000000001")=="L000000001" and safe_cell("10.00")=="10.00"
