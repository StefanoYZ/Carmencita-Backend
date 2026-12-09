"""Decimal geometry. X=length, Y=width, Z=height. Never trusts oriented dimensions."""
from dataclasses import dataclass
from decimal import Decimal as D

ORIENTATIONS = {"LWH": (0, 1, 2), "WLH": (1, 0, 2), "LHW": (0, 2, 1), "HLW": (2, 0, 1), "WHL": (1, 2, 0), "HWL": (2, 1, 0)}
CAPACITY_FACTOR = {"BAJA": D("1.5"), "MEDIA": D(".5"), "ALTA": D(0)}


@dataclass
class Box:
    shipment_id: int
    x: D
    y: D
    z: D
    length: D
    width: D
    height: D
    weight: D
    fragility: str
    orientation_code: str


def make_box(shipment, position, *, enforce_base=True):
    axes = ORIENTATIONS[position.orientation_code]
    dimensions = (shipment.length_cm, shipment.width_cm, shipment.height_cm)
    vertical = {"LARGO_ANCHO": 2, "LARGO_ALTO": 1, "ANCHO_ALTO": 0}.get(shipment.base_orientation)
    if enforce_base and vertical is not None and axes[2] != vertical:
        raise ValueError("La orientación cambia la cara base declarada.")
    return Box(shipment.shipment_id, position.position_x_cm, position.position_y_cm, position.position_z_cm,
               *(dimensions[i] for i in axes), shipment.weight_kg, shipment.fragility, position.orientation_code)


def overlap(a, b):
    return all(min(start_a + size_a, start_b + size_b) > max(start_a, start_b)
               for start_a, size_a, start_b, size_b in (
                   (a.x, a.length, b.x, b.length), (a.y, a.width, b.y, b.width), (a.z, a.height, b.z, b.height)))


def support_area(a, b):
    if b.z + b.height != a.z:
        return D(0)
    return max(D(0), min(a.x + a.length, b.x + b.length) - max(a.x, b.x)) * max(
        D(0), min(a.y + a.width, b.y + b.width) - max(a.y, b.y))


def validate(truck, boxes):
    errors = []
    if sum((b.weight for b in boxes), D(0)) > truck.load_capacity_kg:
        errors.append("El peso total supera la capacidad del vehículo.")
    for i, box in enumerate(boxes):
        if min(box.x, box.y, box.z) < 0 or min(box.length, box.width, box.height, box.weight) <= 0 or (
            box.x + box.length > truck.length_cm or box.y + box.width > truck.width_cm or box.z + box.height > truck.height_cm
        ):
            errors.append(f"Paquete {box.shipment_id}: fuera de los límites del vehículo.")
        if any(overlap(box, other) for other in boxes[:i]):
            errors.append(f"Paquete {box.shipment_id}: solapamiento.")
    # Reject overlap/bounds first: support areas would otherwise be counted twice.
    if errors:
        return errors
    supported = {b.shipment_id: D(0) for b in boxes}
    for box in sorted(boxes, key=lambda b: b.z, reverse=True):
        if box.z == 0:
            supports = []
        else:
            supports = [(other, support_area(box, other)) for other in boxes if other is not box and support_area(box, other) > 0]
            area = sum((area for _, area in supports), D(0))
            if area < box.length * box.width * D(".60"):
                errors.append(f"Paquete {box.shipment_id}: soporte inferior al 60 %.")
            cx, cy = box.x + box.length / 2, box.y + box.width / 2
            if not any(other.x <= cx <= other.x + other.length and other.y <= cy <= other.y + other.width for other, _ in supports):
                errors.append(f"Paquete {box.shipment_id}: centro sin soporte estable.")
            for other, _ in supports:
                longest, shortest = max(other.length, other.width), min(other.length, other.width)
                if longest >= D("2.5") * shortest:
                    center, support_center = (cx, other.x + other.length / 2) if other.length >= other.width else (cy, other.y + other.width / 2)
                    if abs(center - support_center) > longest * D(".30"):
                        errors.append(f"Paquete {box.shipment_id}: efecto palanca sobre soporte largo.")
            restrained = box.x == 0 or box.x + box.length == truck.length_cm or any(
                (other.x + other.length == box.x or box.x + box.length == other.x) and
                max(D(0), min(box.y + box.width, other.y + other.width) - max(box.y, other.y)) *
                max(D(0), min(box.z + box.height, other.z + other.height) - max(box.z, other.z)) >= box.width * box.height * D(".30")
                for other in boxes if other is not box
            )
            if not restrained:
                errors.append(f"Paquete {box.shipment_id}: falta sujeción longitudinal.")
            if area:
                for other, contact in supports:
                    supported[other.shipment_id] += (box.weight + supported[box.shipment_id]) * contact / area
        if supported[box.shipment_id] > box.weight * CAPACITY_FACTOR[box.fragility]:
            errors.append(f"Paquete {box.shipment_id}: carga superior incompatible con fragilidad.")
        # A tall/narrow floor package needs lateral contact rather than free tipping.
        if box.height > 3 * min(box.length, box.width) and box.z == 0:
            lateral = box.y == 0 or box.y + box.width == truck.width_cm or any(
                (other.y + other.width == box.y or box.y + box.width == other.y) and
                max(D(0), min(box.x + box.length, other.x + other.length) - max(box.x, other.x)) *
                max(D(0), min(box.z + box.height, other.z + other.height) - max(box.z, other.z)) >= box.length * box.height * D(".35")
                for other in boxes if other is not box
            )
            if not lateral:
                errors.append(f"Paquete {box.shipment_id}: falta soporte lateral.")
    return list(dict.fromkeys(errors))
