"""Bounded multi-output CART trained from human labels. JSON only; no pickle.

Splits minimize squared error of normalized coordinates and one-hot orientation.
Depth is selected on validation orders, never test orders. Physical rules remain
mandatory constraints; they are not a substitute model or a fallback engine.
"""
import math
from time import perf_counter
from types import SimpleNamespace as NS

from app.modules.loading import physics
from app.modules.ml import learning

FEATURE_NAMES = [
    "length_ratio", "width_ratio", "height_ratio", "weight_ratio", "fragility",
    "base_length_width", "base_length_height", "base_width_height", "base_unspecified",
    "volume_rank", "package_count", "offered_volume_ratio", "offered_weight_ratio",
]
CODES = tuple(physics.ORIENTATIONS)
DEPTHS = (2, 4, 6)
MAX_EXAMPLES = 10000


def features(truck, cargo):
    dimensions = [float(truck[k]) for k in ("length_cm", "width_cm", "height_cm", "load_capacity_kg")]
    if not all(math.isfinite(v) and 0 < v <= 100000 for v in dimensions) or not 1 <= len(cargo) <= 100:
        raise ValueError("Vehículo/cantidad fuera del dominio de entrenamiento.")
    if len({p["shipment_id"] for p in cargo}) != len(cargo):
        raise ValueError("Paquetes duplicados.")
    for p in cargo:
        values = [float(p[k]) for k in ("length_cm", "width_cm", "height_cm", "weight_kg")]
        if not all(math.isfinite(v) and 0 < v <= 100000 for v in values):
            raise ValueError("Características físicas no finitas o fuera de dominio.")
        if p["fragility"] not in ("BAJA", "MEDIA", "ALTA") or p["base_orientation"] not in (
            None, "LARGO_ANCHO", "LARGO_ALTO", "ANCHO_ALTO",
        ):
            raise ValueError("Fragilidad/cara base inválida.")
    volume = lambda p: math.prod(float(p[k]) for k in ("length_cm", "width_cm", "height_cm"))
    # Stable order is available at inference; no coordinates or label-derived rank.
    ordered = sorted(cargo, key=lambda p: (-volume(p), p["shipment_id"]))
    total_volume = sum(volume(p) for p in cargo) / math.prod(dimensions[:3])
    total_weight = sum(float(p["weight_kg"]) for p in cargo) / dimensions[3]
    result = {}
    for rank, p in enumerate(ordered):
        base = p["base_orientation"]
        result[p["shipment_id"]] = learning.feature(truck, p) + [
            float(base == value) for value in ("LARGO_ANCHO", "LARGO_ALTO", "ANCHO_ALTO", None)
        ] + [rank / max(1, len(cargo) - 1), len(cargo) / 100, total_volume, total_weight]
    return result


def rows(groups):
    output = []
    for group in groups:
        truck, cargo = group["truck"], group["packages"]
        vectors = features(truck, cargo)
        by_id = {p["shipment_id"]: learning.namespace(p) for p in cargo}
        positions = group["positions"]
        if not positions or len({p["shipment_id"] for p in positions}) != len(positions):
            raise ValueError("Etiquetas vacías o duplicadas.")
        if any(p["shipment_id"] not in by_id for p in positions):
            raise ValueError("Una etiqueta no pertenece al conjunto ofrecido.")
        boxes = [physics.make_box(by_id[p["shipment_id"]], learning.namespace(p)) for p in positions]
        if physics.validate(learning.namespace(truck), boxes):
            raise ValueError("Etiquetas humanas físicamente inválidas.")
        for p in sorted(positions, key=lambda p: p["shipment_id"]):
            coords = [float(p[f"position_{axis}_cm"]) / float(truck[f"{dim}_cm"])
                      for axis, dim in (("x", "length"), ("y", "width"), ("z", "height"))]
            if not all(math.isfinite(c) and 0 <= c <= 1 for c in coords):
                raise ValueError("Coordenadas no finitas o fuera de dominio.")
            output.append((vectors[p["shipment_id"]], coords + [float(p["orientation_code"] == c) for c in CODES]))
    return output


def fit(samples, depth):
    width = len(samples[0][1])
    sums = [sum(y[k] for _, y in samples) for k in range(width)]
    count = len(samples)
    leaf = {"value": [v / count for v in sums], "samples": count}
    if depth == 0 or count < 4:
        return leaf
    # Total squared sums are constant across candidate partitions. Minimizing
    # SSE equals maximizing sum(sum(left)^2/nleft + sum(right)^2/nright).
    best_gain, best = sum(v * v / count for v in sums) + 1e-10, None
    for column in range(len(samples[0][0])):
        ordered = sorted(samples, key=lambda row: row[0][column])
        thresholds = [i for i in range(2, count - 1) if ordered[i - 1][0][column] < ordered[i][0][column]]
        if len(thresholds) > 32:
            thresholds = [thresholds[int(i * (len(thresholds) - 1) / 31)] for i in range(32)]
        selected, left = set(thresholds), [0.0] * width
        for i, (_, target) in enumerate(ordered, 1):
            left = [a + b for a, b in zip(left, target)]
            if i not in selected:
                continue
            gain = sum(v * v / i + (total - v) ** 2 / (count - i) for v, total in zip(left, sums))
            if gain > best_gain:
                best_gain = gain
                lower, upper = ordered[i - 1][0][column], ordered[i][0][column]
                threshold = lower + (upper - lower) / 2
                # Adjacent float values can round their midpoint to the upper
                # endpoint. <= upper would move the first right sample left,
                # potentially emptying a branch. The lower boundary is safe.
                if threshold >= upper:
                    threshold = lower
                best = (column, threshold)
    if best is None:
        return leaf
    column, threshold = best
    left = [row for row in samples if row[0][column] <= threshold]
    right = [row for row in samples if row[0][column] > threshold]
    if len(left) < 2 or len(right) < 2:
        return leaf
    return {"feature": column, "threshold": threshold, "left": fit(left, depth - 1), "right": fit(right, depth - 1)}


def infer(tree, vector):
    while "value" not in tree:
        tree = tree["left"] if vector[tree["feature"]] <= tree["threshold"] else tree["right"]
    return tree["value"]


def loss(tree, samples):
    return sum(sum((a - b) ** 2 for a, b in zip(infer(tree, x), y)) for x, y in samples) / len(samples)


def train(groups):
    if not 2 <= len(groups) <= 1000:
        raise ValueError("Entrenamiento requiere 2–1000 órdenes independientes.")
    training, validation, _ = learning.split_groups(groups)
    samples, validation_rows = rows(training), rows(validation)
    if not samples:
        raise ValueError("Sin etiquetas para entrenamiento.")
    if len(samples) > MAX_EXAMPLES:
        stride = len(samples) / MAX_EXAMPLES
        samples = [samples[int(i * stride)] for i in range(MAX_EXAMPLES)]
    candidates = []
    # No validation orders: one fixed conservative tree, explicitly not tuned.
    for depth in DEPTHS if validation_rows else (2,):
        tree = fit(samples, depth)
        candidates.append((loss(tree, validation_rows) if validation_rows else 0.0, depth, tree))
    score, depth, tree = min(candidates, key=lambda candidate: (candidate[0], candidate[1]))
    return dict(
        algorithm=learning.ALGORITHM, formatVersion=2, featureNames=FEATURE_NAMES, orientations=list(CODES),
        tree=tree, trainingExamples=len(samples), trainingGroupHashes=[g["groupKey"] for g in training],
        validationGroupHashes=[g["groupKey"] for g in validation],
        trainingInputSha256=learning.digest(training), validationInputSha256=learning.digest(validation),
        splitProtocol="sha256-order-70-15-15-v1",
        selection=dict(maxDepth=depth, minLeafSamples=2, maximumThresholdsPerFeature=32,
                       validationLoss=score if validation_rows else None,
                       validationExamples=len(validation_rows), validationUsed=bool(validation_rows)),
    )


def predict(parameters, truck_data, cargo_data, *, seconds=4.0):
    if parameters.get("formatVersion") != 2 or parameters.get("featureNames") != FEATURE_NAMES:
        raise ValueError("Esquema de características no compatible.")
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("El presupuesto temporal debe ser positivo.")
    start = perf_counter()
    if not cargo_data:
        return []
    vectors = features(truck_data, cargo_data)
    truck = learning.namespace(truck_data)
    dims = (truck.length_cm, truck.width_cm, truck.height_cm)
    boxes, output = [], []
    for cargo in sorted(cargo_data, key=lambda p: (-math.prod(float(p[k]) for k in (
        "length_cm", "width_cm", "height_cm",
    )), p["shipment_id"])):
        if perf_counter() - start >= seconds:
            break
        target = infer(parameters["tree"], vectors[cargo["shipment_id"]])
        # A regression-tree mean can lie between valid human positions, leaving
        # unusable gaps in a tight truck. Use learned coordinates to rank feasible
        # frontier anchors, not to create arbitrary interior positions.
        points = {(learning.D(0), learning.D(0), learning.D(0))}
        for existing in boxes:
            points.update({(existing.x + existing.length, existing.y, existing.z),
                           (existing.x, existing.y + existing.width, existing.z),
                           (existing.x, existing.y, existing.z + existing.height)})
        # The learned coordinate/orientation scores choose among safe candidates.
        # Unseen orientations remain possible; no trained label may disable safety.
        candidates = sorted(
            ((p, code, sum((float(c / limit) - t) ** 2 for c, limit, t in zip(p, dims, target[:3]))
              + 1 - target[3 + index]) for p in points for index, code in enumerate(CODES)),
            key=lambda item: (item[2], item[0][2], item[0][0], item[0][1], item[1]),
        )
        package = learning.namespace(cargo)
        for p, code, _ in candidates:
            if perf_counter() - start >= seconds:
                return output
            position = NS(shipment_id=cargo["shipment_id"], position_x_cm=p[0], position_y_cm=p[1],
                          position_z_cm=p[2], orientation_code=code)
            try:
                box = physics.make_box(package, position)
            except ValueError:
                continue
            if not physics.validate(truck, [*boxes, box]):
                boxes.append(box)
                output.append(dict(shipment_id=box.shipment_id, position_x_cm=str(box.x), position_y_cm=str(box.y),
                                   position_z_cm=str(box.z), orientation_code=code))
                break
    return output
