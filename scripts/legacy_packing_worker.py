"""Read-only legacy kernel adapter, launched in a separate isolated interpreter.

No server, database/repository module, .env or business data is loaded. This is
not the old application's full progressive loading/routing orchestration.
"""
import json
from pathlib import Path
import sys
from time import perf_counter, process_time


def main():
    root, strategy = Path(sys.argv[1]).resolve(), sys.argv[2]
    sys.path.insert(0, str(root))
    from app.modules.optimization_poc.algorithms import get_packing_algorithm
    from app.modules.optimization_poc.models import Package3D, Truck3D

    algorithm = get_packing_algorithm(strategy)
    results = []
    for group in json.load(sys.stdin):
        t = group["truck"]
        truck = Truck3D(id="synthetic", nombre="benchmark", largo_cm=float(t["length_cm"]),
                        ancho_cm=float(t["width_cm"]), alto_cm=float(t["height_cm"]),
                        capacidad_peso_kg=float(t["load_capacity_kg"]))
        cargo = [
            Package3D(id=p["shipment_id"], codigo=f'P{p["shipment_id"]:03}', descripcion="benchmark",
                      destino="TRUJILLO", orden_entrega=1, prioridad=1, fragilidad=p["fragility"],
                      peso_kg=float(p["weight_kg"]), largo_cm=float(p["length_cm"]), ancho_cm=float(p["width_cm"]),
                      alto_cm=float(p["height_cm"]), orientacion_base=p["base_orientation"])
            for p in group["packages"]
        ]
        start, cpu = perf_counter(), process_time()
        placed, weight = [], 0.0
        timed_out = False
        for package in algorithm.order_packages(cargo):
            if perf_counter() - start >= 4:
                timed_out = True
                break
            if weight + package.weight > truck.max_weight:
                continue
            candidate = algorithm.find_placement(package, truck, placed, len(placed) + 1, True)
            if candidate:
                placed.append(candidate)
                weight += package.weight
        results.append(dict(
            wallSeconds=perf_counter() - start, processCpuSeconds=process_time() - cpu,
            timedOut=timed_out or perf_counter() - start > 4,
            placements=[dict(shipment_id=p.package_id, position_x_cm=str(p.z), position_y_cm=str(p.x),
                             position_z_cm=str(p.y), dimensions=[p.depth, p.width, p.height]) for p in placed],
        ))
    print(json.dumps(results, allow_nan=False))


if __name__ == "__main__":
    main()
