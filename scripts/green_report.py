from argparse import ArgumentParser
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path

from sqlalchemy import func, select
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.environmental import Inventory, calculate
from app.core.recovery import local_url, record_report
from app.modules.operations.models import ResourceMeasurement as Metric


def _main():
    parser = ArgumentParser(description="Private resource summaries or explicit environmental inventory arithmetic.")
    parser.add_argument("mode", choices=["resources", "inventory"])
    parser.add_argument("--input", type=Path)
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    if not 1 <= args.days <= 90:
        parser.error("Use a window between 1 and 90 days.")
    if args.mode == "inventory":
        if args.input is None or args.input.stat().st_size > 1_000_000:
            parser.error("Inventory requires an explicit bounded JSON input.")
        report = calculate(Inventory.model_validate_json(args.input.read_text(encoding="utf-8")))
    else:
        local_url(get_settings().database_url)
        if get_settings().environment not in {"test", "development"}:
            parser.error("This exporter is restricted to authorized isolated local data.")
        with get_session_factory()() as session:
            rows = session.execute(select(
                Metric.operation, Metric.outcome, Metric.energy_status,
                func.count(), func.avg(Metric.wall_seconds), func.avg(Metric.process_cpu_seconds),
            ).where(Metric.created_at >= datetime.now(UTC) - timedelta(days=args.days))
             .group_by(Metric.operation, Metric.outcome, Metric.energy_status)
             .order_by(Metric.operation, Metric.outcome, Metric.energy_status))
            report = {"status": "LOCAL_PROCESS_WINDOW_SUMMARY", "windowDays": args.days,
                      "remoteProviderEnergyMeasured": False, "completeSciMeasured": False,
                      "notice": "Process windows may include concurrent work; never sum overlapping windows as system energy.",
                      "groups": [dict(operation=r[0], outcome=r[1], energyStatus=r[2], samples=r[3],
                                      meanWallSeconds=float(r[4]), meanProcessCpuSeconds=float(r[5])) for r in rows]}
    path = record_report(report)
    print(json.dumps(report))
    print(f"Private report: {path}")


def main():
    try:
        _main()
    except Exception:
        # Validation/database errors can contain the rejected private input.
        raise SystemExit("No se pudo generar el reporte; revisa la entrada y configuración privadas.") from None


if __name__ == "__main__":
    main()
