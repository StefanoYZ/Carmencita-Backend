"""Opt-in process-window profiling; no request bodies, identities, tokens or URLs."""
from contextlib import contextmanager
from functools import wraps
import logging
import math
from threading import Lock
from time import perf_counter, process_time

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.errors import AuthError
from app.modules.operations.models import ResourceMeasurement

OPERATIONS = frozenset({"ML_PREPARE", "ML_TRAIN", "ML_EVALUATE", "ML_RECOMMEND"})
_carbon_lock = Lock()
logger = logging.getLogger(__name__)


def carbon_tracker(settings):
    # Offline mode avoids geolocation/network lookups and never estimates Groq's
    # remote hardware. The operator must supply the compute location, not the
    # customer's nationality. This dependency is optional.
    if not settings.codecarbon_country_iso_code:
        raise ValueError("Explicit compute location is required.")
    from codecarbon import OfflineEmissionsTracker
    return OfflineEmissionsTracker(
        country_iso_code=settings.codecarbon_country_iso_code, tracking_mode="process",
        save_to_file=False, save_to_api=False, measure_power_secs=10, log_level="error",
    )


def persist(sample):
    try:
        with get_session_factory()() as session:
            session.add(ResourceMeasurement(**sample))
            session.commit()
    except Exception:
        # Telemetry must never roll back a business operation or leak driver errors.
        logger.warning("RESOURCE_MEASUREMENT_NOT_PERSISTED")


@contextmanager
def operation_window(operation):
    if operation not in OPERATIONS:
        raise ValueError("Operational labels must come from the fixed allowlist.")
    settings = get_settings()
    if not settings.resource_metrics_enabled:
        yield
        return
    sample = dict(operation=operation, outcome="SUCCESS", boundary="BACKEND_PROCESS_WINDOW",
                  energy_status="NOT_MEASURED", energy_kwh=None, emissions_kg=None)
    tracker = None
    acquired = False
    wall, cpu = perf_counter(), process_time()
    try:
        if settings.codecarbon_enabled:
            sample["energy_status"] = "UNAVAILABLE"
            acquired = _carbon_lock.acquire(blocking=False)
            if acquired:
                try:
                    tracker = carbon_tracker(settings)
                    tracker.start()
                except Exception:
                    if tracker is not None:
                        try:
                            tracker.stop()
                        except Exception:
                            pass
                    tracker = None
        try:
            yield
        except AuthError:
            sample["outcome"] = "BUSINESS_ERROR"
            raise
        except BaseException:
            sample["outcome"] = "UNEXPECTED_ERROR"
            raise
    finally:
        sample["wall_seconds"] = max(0, perf_counter() - wall)
        sample["process_cpu_seconds"] = max(0, process_time() - cpu)
        try:
            if tracker is not None:
                try:
                    tracker.stop()
                    data = tracker.final_emissions_data
                    energy, emissions = float(data.energy_consumed), float(data.emissions)
                    if not all(math.isfinite(v) and v >= 0 for v in (energy, emissions)):
                        raise ValueError("Invalid offline estimate.")
                    sample.update(energy_status="ESTIMATED_PROCESS_WINDOW", energy_kwh=energy, emissions_kg=emissions)
                except Exception:
                    pass
        finally:
            if acquired:
                _carbon_lock.release()
        persist(sample)


def measured(operation):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            with operation_window(operation):
                return function(*args, **kwargs)
        return wrapped
    return decorate
