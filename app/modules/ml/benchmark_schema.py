"""Allowlisted anonymized manual benchmark; no operational IDs or free text."""
from typing import Annotated, Literal

from pydantic import ConfigDict, Field

from app.core.schemas import ApiSchema
from app.modules.loading.schemas import Coordinate, Positive


class BenchmarkSchema(ApiSchema):
    # Scientific/offline JSON uses snake_case; the browser uses camelCase.
    model_config = ConfigDict(populate_by_name=True, validate_by_name=True)


class BenchmarkTruck(BenchmarkSchema):
    length_cm: Positive
    width_cm: Positive
    height_cm: Positive
    load_capacity_kg: Positive


class BenchmarkPackage(BenchmarkSchema):
    shipment_id: Annotated[int, Field(ge=1, le=100)]
    length_cm: Positive
    width_cm: Positive
    height_cm: Positive
    weight_kg: Positive
    fragility: Literal["BAJA", "MEDIA", "ALTA"]
    base_orientation: Literal["LARGO_ANCHO", "LARGO_ALTO", "ANCHO_ALTO"] | None


class BenchmarkPosition(BenchmarkSchema):
    shipment_id: Annotated[int, Field(ge=1, le=100)]
    position_x_cm: Coordinate
    position_y_cm: Coordinate
    position_z_cm: Coordinate
    orientation_code: Literal["LWH", "WLH", "LHW", "HLW", "WHL", "HWL"]


class BenchmarkGroup(BenchmarkSchema):
    group_key: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    truck: BenchmarkTruck
    packages: Annotated[list[BenchmarkPackage], Field(min_length=1, max_length=100)]
    positions: Annotated[list[BenchmarkPosition], Field(min_length=1, max_length=100)]
    manual_positions: Annotated[list[BenchmarkPosition], Field(min_length=1, max_length=100)]


class BenchmarkInput(BenchmarkSchema):
    source: Literal["SYNTHETIC", "HUMAN_BENCHMARK"]
    protocol: Literal["offered-cargo-manual-v1"]
    groups: Annotated[list[BenchmarkGroup], Field(min_length=2, max_length=1000)]


def normalized_groups(payload):
    from app.modules.ml import evaluation, learning, supervised
    groups = []
    for item in payload.groups:
        group = item.model_dump(mode="json", by_alias=False)
        group["groupKey"] = group.pop("group_key")
        group["manualPositions"] = group.pop("manual_positions")
        if {p["shipment_id"] for p in group["packages"]} != set(range(1, len(group["packages"]) + 1)):
            raise ValueError("Reindexa los paquetes 1..N dentro de cada orden; no uses IDs operativos.")
        groups.append(group)
    groups.sort(key=lambda g: g["groupKey"])
    learning.split_groups(groups)
    supervised.rows(groups)
    for group in groups:
        _, _, violations = evaluation.layout_metrics(group["truck"], group["packages"], group["manualPositions"])
        if violations:
            raise ValueError("Línea base manual físicamente inválida.")
    return groups
