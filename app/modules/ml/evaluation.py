"""Paired held-out evaluation. Incomplete evidence never becomes acceptance."""
from decimal import Decimal as D
from time import perf_counter, process_time

from app.modules.loading import physics
from app.modules.ml import learning, supervised


def layout_metrics(truck, cargo, positions):
    by_id = {p["shipment_id"]: learning.namespace(p) for p in cargo}
    ids = [p["shipment_id"] for p in positions]
    if len(set(ids)) != len(ids) or any(sid not in by_id for sid in ids):
        raise ValueError("Resultado con paquetes ajenos o repetidos.")
    boxes = [physics.make_box(by_id[p["shipment_id"]], learning.namespace(p)) for p in positions]
    violations = len(physics.validate(learning.namespace(truck), boxes))
    volume = sum((b.length * b.width * b.height for b in boxes), D(0))
    return len(boxes), volume, violations


def heuristic(truck, cargo, *, seconds=4.0):
    # An explicitly untrained ablation using the same safe search, NOT a claim
    # to reproduce the legacy application's different routing/geometry policies.
    parameters = dict(formatVersion=2, featureNames=supervised.FEATURE_NAMES,
                      tree={"value": [0.0] * 3 + [1 / 6] * 6})
    return supervised.predict(parameters, truck, cargo, seconds=seconds)


def evaluate(parameters, groups, *, representative_reviewed, seconds=30.0):
    training, validation, testing = learning.split_groups(groups)
    if not testing:
        raise ValueError("Sin órdenes independientes de prueba.")
    if (parameters["trainingInputSha256"] != learning.digest(training)
            or parameters["validationInputSha256"] != learning.digest(validation)):
        raise ValueError("El modelo no corresponde a las particiones de este dataset.")
    # All labels and independent manual references must obey identical constraints.
    supervised.rows(testing)
    neighbors = learning.train_neighbors(groups)
    variants = {
        "model": lambda t, c: learning.predict(parameters, t, c),
        "previous_neighbors": lambda t, c: learning.predict(neighbors, t, c),
        "untrained_search": heuristic,
    }
    totals = {name: dict(packages=0, volume=D(0), violations=0, wall=0.0, cpu=0.0) for name in variants}
    manual_count, manual_volume, truck_volume, count = 0, D(0), D(0), 0
    paired = []
    start = perf_counter()
    for index, group in enumerate(testing):
        if perf_counter() - start >= seconds:
            break
        truck, cargo = group["truck"], group["packages"]
        baseline = group.get("manualPositions", group["positions"])
        packages, volume, errors = layout_metrics(truck, cargo, baseline)
        if errors or not packages:
            raise ValueError("Línea base manual vacía o físicamente inválida.")
        manual_count += packages
        manual_volume += volume
        truck_volume += D(truck["length_cm"]) * D(truck["width_cm"]) * D(truck["height_cm"])
        case = {}
        # Counterbalance run order; never compare a different set of orders.
        order = list(variants) if index % 2 == 0 else list(reversed(variants))
        for name in order:
            wall, cpu = perf_counter(), process_time()
            positions = variants[name](truck, cargo)
            elapsed_cpu, elapsed_wall = process_time() - cpu, perf_counter() - wall
            placed, occupied, violations = layout_metrics(truck, cargo, positions)
            total = totals[name]
            total["packages"] += placed
            total["volume"] += occupied
            total["violations"] += violations
            total["wall"] += elapsed_wall
            total["cpu"] += elapsed_cpu
            case[name] = dict(packages=placed, usedVolumeCm3=float(occupied),
                              physicalViolations=violations, wallSeconds=elapsed_wall, processCpuSeconds=elapsed_cpu)
        paired.append(case)
        count += 1
    model = totals["model"]
    improvement = float(model["volume"] / manual_volume - 1) if manual_volume else 0
    ratio = model["packages"] / manual_count if manual_count else 0
    # Do not silently accept poorer individual orders using a favorable aggregate.
    no_regression = all(
        pair["model"]["packages"] >= pair[name]["packages"]
        and pair["model"]["usedVolumeCm3"] >= pair[name]["usedVolumeCm3"]
        for pair in paired for name in ("previous_neighbors", "untrained_search")
    )
    prediction_deadlines_met = all(pair["model"]["wallSeconds"] <= 5 for pair in paired)
    conclusive = count >= 30 and count == len(testing) and representative_reviewed and manual_count > 0
    accepted = model["violations"] == 0 and ratio >= .95 and improvement >= .15 and no_regression and prediction_deadlines_met
    summaries = {
        name: dict(packagesPlaced=t["packages"], usedVolumeCm3=float(t["volume"]),
                   physicalViolations=t["violations"], wallSeconds=t["wall"], processCpuSeconds=t["cpu"])
        for name, t in totals.items()
    }
    metrics = dict(
        fit_ratio=ratio, packages_placed=model["packages"], manual_packages_placed=manual_count,
        manual_corrections=None, volume_utilization=float(model["volume"] / truck_volume) if truck_volume else 0,
        manual_volume_utilization=float(manual_volume / truck_volume) if truck_volume else 0,
        relative_volume_improvement=improvement, physical_violations=model["violations"],
        evaluation_seconds=round(perf_counter() - start, 6),
        evaluation_protocol="paired-heldout-cart-v2", evaluated_all_test_orders=count == len(testing),
        comparisons=summaries, paired_orders=paired, non_regression_against_references=no_regression,
        prediction_deadlines_met=prediction_deadlines_met,
        legacy_application_comparison="NOT_RUN", replacement_eligible=False,
    )
    return count, metrics, "ACCEPTED" if conclusive and accepted else "REJECTED" if conclusive else "INCONCLUSIVE"
