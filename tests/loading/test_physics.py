from decimal import Decimal as D
from types import SimpleNamespace as NS
import pytest
from app.modules.loading.physics import Box, make_box, validate

TRUCK = NS(length_cm=D(100), width_cm=D(100), height_cm=D(100), load_capacity_kg=D(100))


def box(sid=1, x=0, y=0, z=0, l=10, w=10, h=10, weight=1, fragility="BAJA"):
    return Box(sid, *map(D, (x, y, z, l, w, h, weight)), fragility, "LWH")


@pytest.mark.parametrize("boxes, fragment", [
    ([box(x=-1)], "límites"), ([box(x=95)], "límites"),
    ([box(), box(2)], "solapamiento"), ([box(weight=101)], "peso"),
    ([box(z=1)], "soporte"), ([box(fragility="ALTA"), box(2, z=10)], "fragilidad"),
    ([box(weight=1), box(2,z=10,weight=1), box(3,z=20,weight=1)], "fragilidad"),
    ([box(x=40), box(2,x=40,z=10)], "longitudinal"),
    ([box(x=40,y=40,l=5,w=5,h=30)], "lateral"),
])
def test_invalid_layouts_are_rejected(boxes, fragment):
    assert any(fragment in error for error in validate(TRUCK, boxes))


def test_legal_floor_touching_boxes_and_supported_stack():
    assert validate(TRUCK, [box(), box(2,x=10)]) == []
    assert validate(TRUCK, [box(weight=10), box(2,z=10,weight=1)]) == []


def test_base_face_is_not_silently_changed_by_rotation():
    shipment = NS(shipment_id=1,length_cm=D(10),width_cm=D(20),height_cm=D(30),weight_kg=D(1),
                  fragility="ALTA",base_orientation="LARGO_ANCHO")
    position = NS(orientation_code="LHW",position_x_cm=D(0),position_y_cm=D(0),position_z_cm=D(0))
    with pytest.raises(ValueError):
        make_box(shipment, position)


def test_hundred_package_validation_is_bounded():
    from time import perf_counter
    boxes = [box(i + 1, x=(i % 10) * 10, y=(i // 10) * 10) for i in range(100)]
    start = perf_counter()
    assert validate(TRUCK, boxes) == []
    assert perf_counter() - start < 5
