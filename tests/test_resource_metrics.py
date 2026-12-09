from types import SimpleNamespace

import pytest
from app.core import resource_metrics as metrics
from app.core.config import get_settings
from app.core.errors import AuthError


@pytest.fixture
def samples(monkeypatch):
    values = []
    monkeypatch.setattr(get_settings(), "resource_metrics_enabled", True)
    monkeypatch.setattr(get_settings(), "codecarbon_enabled", False)
    monkeypatch.setattr(metrics, "persist", values.append)
    return values


def test_disabled_measurements_never_touch_storage_or_optional_sdk(monkeypatch):
    monkeypatch.setattr(get_settings(), "resource_metrics_enabled", False)
    def forbidden(*args): raise AssertionError("Disabled telemetry must be passive.")
    monkeypatch.setattr(metrics, "persist", forbidden)
    monkeypatch.setattr(metrics, "carbon_tracker", forbidden)
    with metrics.operation_window("ML_TRAIN"):
        pass


@pytest.mark.parametrize("error,outcome", [(None,"SUCCESS"),(AuthError("SYNTHETIC","Private text",status_code=409),"BUSINESS_ERROR"),(RuntimeError("Private text"),"UNEXPECTED_ERROR")])
def test_profiles_are_minimized_and_business_errors_are_preserved(samples,error,outcome):
    try:
        with metrics.operation_window("ML_EVALUATE"):
            if error: raise error
    except Exception as caught:
        assert caught is error
    row = samples[0]
    assert row["outcome"] == outcome and row["energy_status"] == "NOT_MEASURED"
    assert row["energy_kwh"] is None and row["emissions_kg"] is None
    assert row["wall_seconds"] >= 0 and row["process_cpu_seconds"] >= 0
    assert "Private text" not in str(row)
    assert set(row) == {"operation","outcome","boundary","energy_status","energy_kwh","emissions_kg","wall_seconds","process_cpu_seconds"}


def test_optional_sdk_unavailable_never_becomes_zero_emissions(samples,monkeypatch):
    monkeypatch.setattr(get_settings(), "codecarbon_enabled", True)
    def missing(_): raise ImportError("Unavailable")
    monkeypatch.setattr(metrics, "carbon_tracker", missing)
    with metrics.operation_window("ML_TRAIN"): pass
    assert samples[0]["energy_status"] == "UNAVAILABLE" and samples[0]["energy_kwh"] is None


def test_offline_estimates_are_labeled_and_never_include_remote_energy(samples,monkeypatch):
    monkeypatch.setattr(get_settings(), "codecarbon_enabled", True)
    tracker = SimpleNamespace(start=lambda: None,stop=lambda: None,final_emissions_data=SimpleNamespace(energy_consumed=.001,emissions=.0002))
    monkeypatch.setattr(metrics, "carbon_tracker", lambda _: tracker)
    with metrics.operation_window("ML_TRAIN"): pass
    assert samples[0]["energy_status"] == "ESTIMATED_PROCESS_WINDOW"
    assert samples[0]["boundary"] == "BACKEND_PROCESS_WINDOW"


def test_overlapping_energy_windows_are_not_double_attributed(samples,monkeypatch):
    monkeypatch.setattr(get_settings(), "codecarbon_enabled", True)
    tracker = SimpleNamespace(start=lambda: None,stop=lambda: None,final_emissions_data=SimpleNamespace(energy_consumed=.001,emissions=.0002))
    monkeypatch.setattr(metrics, "carbon_tracker", lambda _: tracker)
    with metrics.operation_window("ML_TRAIN"):
        with metrics.operation_window("ML_EVALUATE"): pass
    assert [s["energy_status"] for s in samples] == ["UNAVAILABLE","ESTIMATED_PROCESS_WINDOW"]


def test_telemetry_storage_errors_do_not_escape(monkeypatch,caplog):
    def unavailable(): raise RuntimeError("synthetic-private-connection-detail")
    monkeypatch.setattr(metrics, "get_session_factory", unavailable)
    metrics.persist({})
    assert "RESOURCE_MEASUREMENT_NOT_PERSISTED" in caplog.text
    assert "synthetic-private" not in caplog.text


def test_unbounded_operation_labels_are_rejected(samples):
    with pytest.raises(ValueError):
        with metrics.operation_window("arbitrary private description"):
            pass


def test_sdk_adapter_uses_explicit_location_and_disables_files_and_api(monkeypatch):
    import sys
    captured = {}
    def factory(**kwargs):
        captured.update(kwargs)
        return object()
    monkeypatch.setitem(sys.modules, "codecarbon", SimpleNamespace(OfflineEmissionsTracker=factory))
    settings = SimpleNamespace(codecarbon_country_iso_code="USA")
    metrics.carbon_tracker(settings)
    assert captured["save_to_file"] is False and captured["save_to_api"] is False
    assert captured["country_iso_code"] == "USA" and captured["tracking_mode"] == "process"


def test_failed_tracker_start_gets_best_effort_cleanup(samples,monkeypatch):
    monkeypatch.setattr(get_settings(), "codecarbon_enabled", True)
    stopped = []
    def failed_start(): raise RuntimeError("Synthetic tracker startup failure")
    tracker = SimpleNamespace(start=failed_start,stop=lambda: stopped.append(True))
    monkeypatch.setattr(metrics, "carbon_tracker", lambda _: tracker)
    with metrics.operation_window("ML_TRAIN"): pass
    assert stopped == [True] and samples[0]["energy_status"] == "UNAVAILABLE"
