"""Explicit local backup/restore. Default is dry-run; never uses Cloud SQL."""
from argparse import ArgumentParser
from datetime import UTC, datetime
import json
from pathlib import Path
import secrets

from app.core.artifacts import LocalArtifactStore, get_artifact_store
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core import recovery


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "restore"])
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--target-db", help="Existing empty carmencita_recovery_<12-32 hex> database.")
    args = parser.parse_args()
    settings = get_settings()
    source = recovery.local_url(settings.database_url)
    if settings.environment not in {"test", "development"}:
        parser.error("This procedure does not authorize production recovery.")
    if not args.execute:
        print(json.dumps({"mode": "DRY_RUN", "operation": args.operation, "databaseChanged": False,
                          "requiresPrivateBundleAndExplicitExecution": True}))
        return
    bundle = args.bundle or recovery.recovery_root() / ("bundle-" + secrets.token_hex(8))
    report = None
    try:
        if args.operation == "backup":
            with get_session_factory()() as session:
                manifest = recovery.backup_bundle(session, get_artifact_store(), bundle)
            report = {"status": "LOCAL_BACKUP_COMPLETED", "verifiedObjects": len(manifest.artifacts),
                      "schemaVersion": manifest.schema_version, "restorationVerified": False}
        else:
            if args.bundle is None or not args.target_db:
                parser.error("Restore requires --bundle and an explicitly created empty --target-db.")
            target = source.set(database=args.target_db)
            recovery.local_url(target, restore=True)
            store = LocalArtifactStore(recovery.recovery_root() / ("restored-objects-" + secrets.token_hex(8)))
            report = recovery.restore_bundle(bundle, target, store)
    except Exception as error:
        report = {"status": "FAILED", "operation": args.operation, "failureType": type(error).__name__,
                  "completedAt": datetime.now(UTC).isoformat(), "productionSlaCertified": False}
    path = recovery.record_report(report)
    print(json.dumps(report))
    print(f"Private recovery report: {path}")
    if report["status"] == "FAILED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
