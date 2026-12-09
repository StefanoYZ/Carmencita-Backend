import pytest
from app.core import green_benchmark as green


def test_synthetic_benchmark_checks_both_profiles_and_does_not_claim_carbon():
    report = green.benchmark(repetitions=2,groups=10,packages=4,memory_repetitions=1)
    assert report["status"] == "VERIFIED_SYNTHETIC_LOCAL_COMPARISON"
    assert report["representativeBusinessDataset"] is False and report["modelActivationPerformed"] is False
    assert report["energyKwh"] is None and report["carbonGco2"] is None and report["sciGco2PerUnit"] is None
    assert {s["scenario"] for s in report["scenarios"]} == {"unique_package_features","repeated_package_features"}
    for case in report["scenarios"]:
        assert case["layoutsIdentical"] and case["physicalViolations"] == 0
        for variant in ("baseline","optimized"):
            assert case[variant]["wallSeconds"]["samples"] == 2
            assert len(case[variant]["rawSamples"]["wallSeconds"]) == 2
            assert case[variant]["pythonAllocationPeakBytes"]["samples"] == 1


@pytest.mark.parametrize("arguments",[{"repetitions":1},{"memory_repetitions":0},{"groups":1000},{"packages":101}])
def test_benchmark_workload_is_bounded(arguments):
    with pytest.raises(ValueError):
        green.benchmark(**arguments)


def test_invalid_layout_never_becomes_an_efficiency_claim(monkeypatch):
    monkeypatch.setattr(green.learning, "predict", lambda *args,**kwargs: [])
    with pytest.raises(ValueError):
        green.benchmark(repetitions=2,groups=10,packages=4,memory_repetitions=1)
