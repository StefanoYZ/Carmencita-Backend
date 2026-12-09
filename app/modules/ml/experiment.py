"""Local comparison tooling. Never imported by recommendation endpoints."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from app.modules.loading import physics
from app.modules.ml import evaluation, learning

STRATEGIES = ("FIRST_FIT_3D", "BEST_FIT_3D", "BEST_FIT_DECREASING_3D", "WORST_FIT", "MINIMAX", "MAXIMIN")


def synthetic_groups(count=200):
    """Spacious/tight floor, stacking and different bases; never human evidence."""
    if not 20 <= count <= 1000:
        raise ValueError("Use 20–1000 synthetic orders.")
    groups = []
    for i in range(count):
        scale = 1 + (i % 5) / 10
        truck = dict(length_cm=str(120 * scale), width_cm=str(80 * scale),
                     height_cm=str(80 * scale), load_capacity_kg="1000")
        cargo, positions = [], []
        x = 0
        for j in range(4 + i % 3):
            length, width, height = (10 + (i + j) % 4) * scale, (8 + (i + j) % 3) * scale, (5 + j % 3) * scale
            code = "LWH" if (i + j) % 2 else "WLH"
            cargo.append(dict(shipment_id=j + 1, length_cm=f"{length:.2f}", width_cm=f"{width:.2f}",
                              height_cm=f"{height:.2f}", weight_kg=str(1 + j % 4),
                              fragility=("BAJA", "MEDIA", "ALTA")[j % 3], base_orientation="LARGO_ANCHO"))
            positions.append(dict(shipment_id=j + 1, position_x_cm=f"{x:.2f}", position_y_cm="0",
                                  position_z_cm="0", orientation_code=code))
            x += length if code == "LWH" else width
        if i % 4 == 1:
            # Tight floor, no vertical spare room: all twelve cells are needed.
            truck = dict(length_cm="60", width_cm="40", height_cm="10", load_capacity_kg="100")
            cargo, positions = [], []
            for j in range(12):
                cargo.append(dict(shipment_id=j + 1, length_cm="10", width_cm="20", height_cm="10",
                                  weight_kg="1", fragility="ALTA", base_orientation="LARGO_ANCHO"))
                positions.append(dict(shipment_id=j + 1, position_x_cm=str(j % 6 * 10),
                                      position_y_cm=str(j // 6 * 20), position_z_cm="0", orientation_code="LWH"))
        elif i % 4 == 2:
            # Six heavy floor supports and six light upper boxes, with safe
            # contact/restraint and load propagation under the current rules.
            truck = dict(length_cm="30", width_cm="20", height_cm="20", load_capacity_kg="100")
            cargo, positions = [], []
            for j in range(12):
                cargo.append(dict(shipment_id=j + 1, length_cm="10", width_cm="10", height_cm="10",
                                  weight_kg="4" if j < 6 else "1", fragility="BAJA" if j < 6 else "ALTA",
                                  base_orientation="LARGO_ANCHO"))
                cell = j % 6
                positions.append(dict(shipment_id=j + 1, position_x_cm=str(cell % 3 * 10),
                                      position_y_cm=str(cell // 3 * 10), position_z_cm="0" if j < 6 else "10",
                                      orientation_code="LWH"))
        elif i % 4 == 3:
            truck = dict(length_cm="160", width_cm="40", height_cm="40", load_capacity_kg="100")
            cargo, positions, x = [], [], 0
            for j in range(6):
                base, code, length = ("LARGO_ALTO", "LHW", 10) if j % 2 else ("ANCHO_ALTO", "WHL", 20)
                cargo.append(dict(shipment_id=j + 1, length_cm="10", width_cm="20", height_cm="30",
                                  weight_kg="1", fragility="MEDIA", base_orientation=base))
                positions.append(dict(shipment_id=j + 1, position_x_cm=str(x), position_y_cm="0",
                                      position_z_cm="0", orientation_code=code))
                x += length
        groups.append(dict(groupKey=hashlib.sha256(f"cart-synthetic-{i}".encode()).hexdigest(),
                           truck=truck, packages=cargo, positions=positions,
                           manualPositions=[dict(p) for p in positions]))
    return groups


def source_hash(root):
    files = sorted((root / "app/modules/optimization_poc").rglob("*.py"))
    if not files:
        raise ValueError("No se encontró el núcleo legacy.")
    return learning.digest({str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in files})


def convert_legacy(group, positions):
    by_id = {p["shipment_id"]: p for p in group["packages"]}
    output = []
    verticals = {"LARGO_ANCHO": 2, "LARGO_ALTO": 1, "ANCHO_ALTO": 0}
    for raw in positions:
        p = dict(raw)
        package = by_id[p["shipment_id"]]
        dimensions = [float(package[k]) for k in ("length_cm", "width_cm", "height_cm")]
        actual = p.pop("dimensions")
        matches = [code for code, axes in physics.ORIENTATIONS.items()
                   if (package["base_orientation"] is None or axes[2] == verticals[package["base_orientation"]])
                   and all(abs(dimensions[axis] - value) <= 1e-6 for axis, value in zip(axes, actual))]
        if not matches:
            raise ValueError("Dimensiones/orientación legacy no compatibles.")
        p["orientation_code"] = matches[0]
        output.append(p)
    return output


def compare_legacy(groups, *, root):
    root = Path(root).resolve()
    before = source_hash(root)
    worker = Path(__file__).resolve().parents[3] / "scripts/legacy_packing_worker.py"
    reports = {}
    # No inherited API/DB/cloud secrets. -I ignores Python environment; -B keeps
    # legacy read-only, including bytecode. Explicit caller-supplied local repo.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "LOCALAPPDATA",
    }}
    for strategy in STRATEGIES:
        completed = subprocess.run(
            [sys.executable, "-I", "-B", str(worker), str(root), strategy],
            input=json.dumps(groups), text=True, encoding="utf-8", capture_output=True,
            env=env, timeout=max(15, len(groups) * 6), check=True,
        )
        runs = json.loads(completed.stdout)
        if len(runs) != len(groups):
            raise ValueError("Comparación legacy incompleta.")
        cases = []
        for group, run in zip(groups, runs):
            try:
                positions = convert_legacy(group, run["placements"])
                placed, volume, violations = evaluation.layout_metrics(group["truck"], group["packages"], positions)
                case = dict(packages=placed, usedVolumeCm3=float(volume), physicalViolations=violations)
            except (ValueError, KeyError):
                case = dict(packages=None, usedVolumeCm3=None, physicalViolations=None, status="INVALID_MAPPING")
            cases.append({**case, **{k: run[k] for k in ("wallSeconds", "processCpuSeconds", "timedOut")}})
        reports[strategy] = cases
    if source_hash(root) != before:
        raise ValueError("El código legacy cambió durante la comparación.")
    return dict(sourceSha256=before, strategies=reports,
                scope="legacy order_packages/find_placement kernels, fixed destination; not full progressive/routing service",
                comparableBusinessScope=False)
