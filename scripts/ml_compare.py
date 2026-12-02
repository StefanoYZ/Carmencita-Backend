"""Explicit local experiment. Never writes business DB or activates a model."""
from argparse import ArgumentParser
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import platform

from app.core.recovery import record_report
from app.modules.ml import experiment, learning
from app.modules.ml.benchmark_schema import BenchmarkInput, normalized_groups


def main():
    parser = ArgumentParser(description="Local supervised model/previous-kernel comparison; no activation or deletion.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--synthetic", action="store_true")
    source.add_argument("--input", type=Path, help="Strict anonymized BenchmarkInput JSON; no automatic representativeness.")
    parser.add_argument("--legacy-root", type=Path, help="Read-only local source, kernels only.")
    args = parser.parse_args()
    try:
        if args.synthetic:
            groups, provenance = experiment.synthetic_groups(), "SYNTHETIC"
        else:
            if args.input.stat().st_size > 20 * 1024 * 1024:
                raise ValueError("Input too large.")
            payload = BenchmarkInput.model_validate_json(args.input.read_text(encoding="utf-8"))
            provenance = payload.source
            groups = normalized_groups(payload)
        parameters = learning.train(groups)
        count, metrics, result = learning.evaluate(parameters, groups, representative_reviewed=False)
        _, _, testing = learning.split_groups(groups)
        report = dict(completedAt=datetime.now(UTC).isoformat(), protocol="supervised-packing-experiment-v2",
                      source=provenance, datasetSha256=learning.digest(groups), modelSha256=learning.digest(parameters),
                      algorithm=parameters["algorithm"], selection=parameters["selection"],
                      trainingExamples=parameters["trainingExamples"], testOrders=count,
                      acceptance=result, metrics=metrics, modelActivated=False,
                      legacyRemovalAuthorized=False, energyKwh=None, sciGco2PerUnit=None)
        module_root = Path(learning.__file__).parent
        report["implementationSha256"] = learning.digest({
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(module_root.glob("*.py"))
        })
        report["environment"] = dict(python=platform.python_version(), system=platform.system(),
                                     architecture=platform.machine())
        if args.synthetic:
            report["syntheticProfiles"] = ["spacious_floor", "tight_floor", "supported_stacking", "different_base_faces"]
            report["purpose"] = "DEVELOPMENT_SYNTHETIC_REGRESSION_NOT_BUSINESS_ACCEPTANCE"
        if args.legacy_root:
            legacy = experiment.compare_legacy(testing, root=args.legacy_root)
            paired = metrics["paired_orders"]
            legacy["modelStrictlyBetterEveryKernel"] = all(
                all(old["physicalViolations"] == 0 and not old["timedOut"]
                    and current["model"]["packages"] >= old["packages"]
                    and current["model"]["usedVolumeCm3"] >= old["usedVolumeCm3"]
                    for current, old in zip(paired, cases))
                and sum(p["model"]["usedVolumeCm3"] for p in paired) > sum(p["usedVolumeCm3"] or 0 for p in cases)
                for cases in legacy["strategies"].values()
            ) if count == len(testing) else False
            report["legacyComparison"] = legacy
        path = record_report(report)
    except Exception:
        raise SystemExit("No se completó una comparación válida; no se autoriza aceptación ni borrado.") from None
    print(json.dumps(dict(reportPath=str(path), algorithm=report["algorithm"], source=provenance,
                         testOrders=count, acceptance=result, selection=report["selection"],
                         comparisons=metrics["comparisons"],
                         legacyKernelSuperiority=report.get("legacyComparison", {}).get("modelStrictlyBetterEveryKernel"),
                         legacyRemovalAuthorized=False), allow_nan=False))


if __name__ == "__main__":
    main()
