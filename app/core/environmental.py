"""Explicit inventory arithmetic, never a fabricated measurement or carbon offset."""
from decimal import Decimal
from typing import Literal
from pydantic import Field
from app.core.schemas import ApiSchema


class Component(ApiSchema):
    name: Literal["frontend", "backend", "database", "network", "remote_ai", "private_storage"]
    energy_kwh: Decimal = Field(ge=0)
    physical_grid_gco2_per_kwh: Decimal = Field(ge=0)
    energy_source: Literal["METER", "PROVIDER_REPORT", "MODEL"]


class Inventory(ApiSchema):
    components: list[Component] = Field(min_length=1, max_length=6)
    functional_unit: Literal["admitted_shipment", "delivered_shipment", "completed_load_order"]
    functional_units: int = Field(ge=1)
    functional_units_verified: bool = False
    boundary_complete: bool = False
    embodied_gco2: Decimal | None = Field(default=None, ge=0)


def calculate(inventory: Inventory) -> dict:
    if len({item.name for item in inventory.components}) != len(inventory.components):
        raise ValueError("Each component must occur only once.")
    energy = sum((item.energy_kwh for item in inventory.components), Decimal(0))
    operational = sum((item.energy_kwh * item.physical_grid_gco2_per_kwh for item in inventory.components), Decimal(0))
    complete = inventory.boundary_complete and inventory.functional_units_verified and inventory.embodied_gco2 is not None
    return {
        "status": "CALCULATED_FROM_SUPPLIED_INPUTS_NOT_CERTIFICATION",
        "validatedInventory": inventory.model_dump(mode="json", by_alias=True),
        "functionalUnit": inventory.functional_unit, "functionalUnits": inventory.functional_units,
        "energyKwh": str(energy), "operationalGco2": str(operational),
        "operationalGco2PerUnit": str(operational / inventory.functional_units),
        "sciGco2PerUnit": str((operational + inventory.embodied_gco2) / inventory.functional_units) if complete else None,
        "boundaryComplete": inventory.boundary_complete, "functionalUnitsVerified": inventory.functional_units_verified,
        "embodiedEmissionsIncluded": inventory.embodied_gco2 is not None,
        "hasModeledEnergy": any(item.energy_source == "MODEL" for item in inventory.components),
        "offsetsAndAvoidedEmissionsIncluded": False,
        "missingEvidence": [] if complete else ["Complete system boundary, verified functional units and embodied emissions are required for a complete SCI calculation."],
    }
