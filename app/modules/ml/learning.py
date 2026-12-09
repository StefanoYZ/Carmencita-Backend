"""Versioned supervised packing with physical safety; previous model for comparison."""
from decimal import Decimal as D
import hashlib
import json
from heapq import nsmallest
from time import perf_counter
from types import SimpleNamespace as NS
from app.modules.loading import physics

ALGORITHM = "supervised-cart-packing-v2"
NEIGHBOR_ALGORITHM = "nearest-label-physical-search-v1"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def split_groups(groups):
    if len({g["groupKey"] for g in groups}) != len(groups):
        raise ValueError("Una orden no puede aparecer dos veces en las particiones.")
    ordered = sorted(groups, key=lambda g: hashlib.sha256(g["groupKey"].encode()).hexdigest())
    train_end, validation_end = int(len(ordered) * .70), int(len(ordered) * .85)
    return ordered[:train_end], ordered[train_end:validation_end], ordered[validation_end:]


def feature(truck, cargo):
    return [float(cargo["length_cm"]) / float(truck["length_cm"]), float(cargo["width_cm"]) / float(truck["width_cm"]),
            float(cargo["height_cm"]) / float(truck["height_cm"]), float(cargo["weight_kg"]) / float(truck["load_capacity_kg"]),
            {"BAJA": 0, "MEDIA": .5, "ALTA": 1}[cargo["fragility"]]]


def train_neighbors(groups):
    training, _, _ = split_groups(groups)
    examples = []
    for group in training:
        labels = {p["shipment_id"]: p for p in group["positions"]}
        for cargo in group["packages"]:
            p = labels.get(cargo["shipment_id"])
            if p:
                examples.append(dict(features=feature(group["truck"], cargo), orientation=p["orientation_code"],
                    position=[float(p[f"position_{axis}_cm"]) / float(group["truck"][f"{dim}_cm"])
                              for axis, dim in (("x","length"),("y","width"),("z","height"))]))
    if not examples:
        raise ValueError("No existen grupos de entrenamiento válidos.")
    if len(examples) > 10000:
        stride = len(examples) / 10000
        examples = [examples[int(i * stride)] for i in range(10000)]
    return {"algorithm": NEIGHBOR_ALGORITHM, "examples": examples,
             "trainingGroupHashes": [g["groupKey"] for g in training]}


def train(groups):
    from app.modules.ml.supervised import train as fit
    return fit(groups)


def namespace(data):
    return NS(**{key: D(value) if key.endswith("_cm") or key in {"weight_kg","load_capacity_kg"} else value for key,value in data.items()})


def predict(parameters, truck_data, cargo_data, *, seconds=4.0, reuse_neighbors=True):
    if parameters.get("algorithm") == ALGORITHM:
        from app.modules.ml.supervised import predict as infer
        return infer(parameters, truck_data, cargo_data, seconds=seconds)
    if parameters.get("algorithm") != NEIGHBOR_ALGORITHM:
        raise ValueError("Versión de modelo no compatible; no se usa un motor alternativo.")
    return _predict_neighbors(parameters, truck_data, cargo_data, seconds=seconds, reuse_neighbors=reuse_neighbors)


def _predict_neighbors(parameters, truck_data, cargo_data, *, seconds=4.0, reuse_neighbors=True):
    start = perf_counter()
    truck = namespace(truck_data)
    boxes, output = [], []
    # Request-local only: immutable model/input for this call. Never cache client
    # data globally or reuse a neighborhood across model versions.
    neighbor_cache = {}
    dimensions = (truck.length_cm, truck.width_cm, truck.height_cm)
    for cargo in sorted(cargo_data, key=lambda p: -float(p["length_cm"]) * float(p["width_cm"]) * float(p["height_cm"])):
        if perf_counter() - start > seconds:
            break
        target = feature(truck_data, cargo)
        cache_key = tuple(target)
        neighbors = neighbor_cache.get(cache_key) if reuse_neighbors else None
        if neighbors is None:
            neighbors = nsmallest(5, parameters["examples"], key=lambda sample: sum((a-b)**2 for a,b in zip(sample["features"], target)))
            if reuse_neighbors:
                neighbor_cache[cache_key] = neighbors
        package = namespace(cargo)
        points = {tuple((D(str(c)) * limit).quantize(D(".01")) for c,limit in zip(sample["position"], dimensions)) for sample in neighbors}
        points.add((D(0),D(0),D(0)))
        for existing in boxes:
            points.update({(existing.x + existing.length,existing.y,existing.z),
                           (existing.x,existing.y + existing.width,existing.z),
                           (existing.x,existing.y,existing.z + existing.height)})
        found = False
        codes = list(dict.fromkeys(sample["orientation"] for sample in neighbors))
        for point in sorted(points, key=lambda p:(p[2],p[0],p[1])):
            if found or perf_counter() - start > seconds:
                break
            for code in codes:
                p = NS(shipment_id=cargo["shipment_id"], position_x_cm=point[0],position_y_cm=point[1],position_z_cm=point[2],orientation_code=code)
                try:
                    box = physics.make_box(package, p)
                except ValueError:
                    continue
                if not physics.validate(truck, [*boxes,box]):
                    boxes.append(box)
                    output.append(dict(shipment_id=box.shipment_id,position_x_cm=str(box.x),position_y_cm=str(box.y),
                                       position_z_cm=str(box.z),orientation_code=code))
                    found = True
                    break
    return output


def evaluate(parameters, groups, *, representative_reviewed):
    if parameters.get("algorithm") == ALGORITHM:
        from app.modules.ml.evaluation import evaluate as compare
        return compare(parameters, groups, representative_reviewed=representative_reviewed)
    if parameters.get("algorithm") != NEIGHBOR_ALGORITHM:
        raise ValueError("Versión de modelo no compatible.")
    _, _, testing = split_groups(groups)
    if not testing:
        raise ValueError("No existen órdenes independientes en la partición de prueba.")
    start = perf_counter()
    count = placed = manual = violations = 0
    predicted_volume = manual_volume = truck_volume = D(0)
    for group in testing:
        if perf_counter() - start > 30:
            break
        positions = predict(parameters, group["truck"], group["packages"])
        cargo = {p["shipment_id"]: namespace(p) for p in group["packages"]}
        boxes = [physics.make_box(cargo[p["shipment_id"]], namespace(p)) for p in positions]
        violations += len(physics.validate(namespace(group["truck"]), boxes))
        count += 1
        placed += len(positions)
        manual += len(group["positions"])
        predicted_volume += sum((b.length * b.width * b.height for b in boxes), D(0))
        manual_volume += sum((cargo[p["shipment_id"]].length_cm * cargo[p["shipment_id"]].width_cm * cargo[p["shipment_id"]].height_cm for p in group["positions"]), D(0))
        truck_volume += D(group["truck"]["length_cm"]) * D(group["truck"]["width_cm"]) * D(group["truck"]["height_cm"])
    ratio = placed / manual if manual else 0
    improvement = float(predicted_volume / manual_volume - 1) if manual_volume else 0
    conclusive = count >= 30 and count == len(testing) and representative_reviewed and manual > 0
    accepted = violations == 0 and ratio >= .95 and improvement >= .15
    return count, {
        "fit_ratio":ratio, "packages_placed":placed, "manual_packages_placed":manual, "manual_corrections":0,
        "volume_utilization":float(predicted_volume / truck_volume) if truck_volume else 0,
        "manual_volume_utilization":float(manual_volume / truck_volume) if truck_volume else 0,
        "relative_volume_improvement":improvement, "physical_violations":violations,
        "evaluation_seconds":round(perf_counter()-start,6),
    }, "ACCEPTED" if conclusive and accepted else "REJECTED" if conclusive else "INCONCLUSIVE"
