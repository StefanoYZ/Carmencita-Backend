"""Deterministic synthetic packing-kernel A/B benchmark, without DB/network/PII."""
from datetime import UTC, datetime
import gc
import hashlib
import math
import os
from pathlib import Path
import platform
from statistics import mean, median, stdev
from time import get_clock_info, perf_counter, process_time
import tracemalloc

from app.modules.loading import physics
from app.modules.ml import learning


def synthetic_workload(*, groups=360, packages=24, unique=False):
    if not 10 <= groups <= 600 or not 1 <= packages <= 100:
        raise ValueError("Bounded synthetic workloads require 10-600 groups and 1-100 packages.")
    truck = dict(length_cm="1000", width_cm="1000", height_cm="100", load_capacity_kg="10000")

    def package(index, sid):
        return dict(shipment_id=sid, length_cm=str(10 + index % 7), width_cm=str(10 + index % 5),
                    height_cm=str(10 + index % 3), weight_kg=str(1 + index % 11),
                    fragility="BAJA", base_orientation="LARGO_ANCHO")

    source = [
        dict(groupKey=f"synthetic-green-{i}", truck=truck,
             packages=[package((i + j) % 32, j + 1) for j in range(12)],
             positions=[dict(shipment_id=j + 1, position_x_cm=str(j * 30), position_y_cm="0",
                             position_z_cm="0", orientation_code="LWH") for j in range(12)])
        for i in range(groups)
    ]
    cargo = [package(i if unique else i % 4, i + 1) for i in range(packages)]
    # Keep protocol v1 comparable to its recorded results after the default model
    # changes. This benchmark is specifically neighbor reuse, not CART acceptance.
    return learning.train_neighbors(source), truck, cargo


def _validate(output, truck, cargo):
    if len(output) != len(cargo) or len({p["shipment_id"] for p in output}) != len(cargo):
        raise ValueError("Incomplete benchmark layout; no valid efficiency comparison.")
    by_id = {p["shipment_id"]: learning.namespace(p) for p in cargo}
    boxes = [physics.make_box(by_id[p["shipment_id"]], learning.namespace(p)) for p in output]
    if physics.validate(learning.namespace(truck), boxes):
        raise ValueError("A benchmark variant violates physical constraints.")
    return learning.digest(output)


def _summary(samples):
    values = sorted(samples)
    return dict(samples=len(values), mean=mean(values), median=median(values),
                p95=values[max(0, math.ceil(len(values) * .95) - 1)],
                minimum=values[0], maximum=values[-1], standardDeviation=stdev(values) if len(values) > 1 else 0)


def benchmark(*, repetitions=30, groups=360, packages=24, memory_repetitions=3):
    if not 2 <= repetitions <= 100 or not 1 <= memory_repetitions <= 5:
        raise ValueError("Use 2-100 timed pairs and 1-5 separate memory pairs.")
    if tracemalloc.is_tracing():
        raise ValueError("Run memory profiling in its own process, not alongside an active profiler.")
    scenarios = []
    for unique in (False, True):
        parameters, truck, cargo = synthetic_workload(groups=groups, packages=packages, unique=unique)
        expected = None

        def predict(reuse):
            nonlocal expected
            result = learning.predict(parameters, truck, cargo, seconds=30, reuse_neighbors=reuse)
            digest = _validate(result, truck, cargo)
            if expected is not None and digest != expected:
                raise ValueError("Variants do not produce identical ordered layouts.")
            expected = digest
            return result

        # Warm-up is explicit, symmetric and excluded from the timed samples.
        predict(False)
        predict(True)
        samples = {False: {"wall": [], "cpu": [], "peak": []}, True: {"wall": [], "cpu": [], "peak": []}}
        for pair in range(repetitions):
            for reuse in ((False, True) if pair % 2 == 0 else (True, False)):
                gc.collect()
                wall, cpu = perf_counter(), process_time()
                output = learning.predict(parameters, truck, cargo, seconds=30, reuse_neighbors=reuse)
                cpu_elapsed, wall_elapsed = process_time() - cpu, perf_counter() - wall
                if _validate(output, truck, cargo) != expected:
                    raise ValueError("Layout equivalence failed during timing.")
                samples[reuse]["wall"].append(wall_elapsed)
                samples[reuse]["cpu"].append(cpu_elapsed)
        # tracemalloc changes execution cost, so its runs are not latency samples.
        for pair in range(memory_repetitions):
            for reuse in ((False, True) if pair % 2 == 0 else (True, False)):
                gc.collect()
                tracemalloc.start()
                try:
                    output = learning.predict(parameters, truck, cargo, seconds=30, reuse_neighbors=reuse)
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                if _validate(output, truck, cargo) != expected:
                    raise ValueError("Layout equivalence failed during memory profiling.")
                samples[reuse]["peak"].append(peak)
        baseline, optimized = [
            dict(wallSeconds=_summary(samples[reuse]["wall"]), processCpuSeconds=_summary(samples[reuse]["cpu"]),
                 pythonAllocationPeakBytes=_summary(samples[reuse]["peak"]),
                 rawSamples=dict(wallSeconds=samples[reuse]["wall"], processCpuSeconds=samples[reuse]["cpu"],
                                 pythonAllocationPeakBytes=samples[reuse]["peak"]))
            for reuse in (False, True)
        ]
        scenarios.append(dict(
            scenario="unique_package_features" if unique else "repeated_package_features",
            inputSha256=learning.digest(dict(parameters=parameters, truck=truck, cargo=cargo)),
            orderedLayoutSha256=expected, packages=packages, trainingExamples=len(parameters["examples"]),
            layoutsIdentical=True, physicalViolations=0, baseline=baseline, optimized=optimized,
            relativeMedianWallReduction=1 - optimized["wallSeconds"]["median"] / baseline["wallSeconds"]["median"],
            relativeMeanCpuReduction=(1 - optimized["processCpuSeconds"]["mean"] / baseline["processCpuSeconds"]["mean"])
            if baseline["processCpuSeconds"]["mean"] > 0 else None,
        ))
    return dict(
        status="VERIFIED_SYNTHETIC_LOCAL_COMPARISON", completedAt=datetime.now(UTC).isoformat(),
        protocol="packing-neighbor-reuse-ab-v1", baseline="same predictor with request-local neighbor reuse disabled",
        optimized="same predictor with request-local neighbor reuse enabled",
        scope="packing kernel only; excludes API, DB, Redis, browser and external providers",
        synthetic=True, representativeBusinessDataset=False, modelActivationPerformed=False,
        functionalUnit="one complete physically valid prediction for the declared synthetic package set",
        energyKwh=None, carbonGco2=None, sciGco2PerUnit=None, energyStatus="NOT_MEASURED",
        repetitions=repetitions, memoryRepetitions=memory_repetitions,
        warmupCallsPerVariantPerScenario=1, timedPairOrder="AB/BA alternating",
        cpuClockResolutionSeconds=get_clock_info("process_time").resolution,
        environment=dict(python=platform.python_version(), system=platform.system(), architecture=platform.machine(),
                         logicalCpuCount=os.cpu_count()),
        learningSourceSha256=hashlib.sha256(Path(learning.__file__).read_bytes()).hexdigest(),
        benchmarkSourceSha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        scenarios=scenarios,
        limitations=["CPU is a process window, not physical electricity.",
                     "Python allocation peak is not RSS or total hardware memory.",
                     "No thermal/power calibration; ordinary local background activity may add noise.",
                     "Synthetic repeated and unique package profiles do not establish ML business acceptance."],
    )
