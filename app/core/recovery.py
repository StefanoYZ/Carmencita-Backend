"""Native, snapshot-consistent recovery bundles for explicitly isolated local data.

Cloud/production recovery requires a separate authorized procedure. Bundles contain
private data: filesystem access controls are not a claim of encryption at rest.
"""
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import secrets
import subprocess
from time import perf_counter

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.artifacts import verified_bytes


class BundleManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format_version: int = Field(default=1, ge=1, le=1)
    snapshot_at: datetime
    completed_at: datetime
    schema_version: int = Field(ge=1)
    database_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    table_counts: dict[str, int]
    artifacts: dict[str, str]


def recovery_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share"))) / "Carmencita/recovery"


def private_directory(path: Path) -> Path:
    path = path.resolve()
    root = recovery_root().resolve()
    if not path.is_relative_to(root):
        raise ValueError("Recovery files must remain inside the private recovery root.")
    root.mkdir(parents=True, exist_ok=True)
    path.mkdir(parents=True, exist_ok=True)
    for directory in {root, path}:
        if os.name == "nt":
            account = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ['USERNAME']}".lstrip("\\")
            subprocess.run(["icacls", str(directory), "/inheritance:r", "/grant:r", f"{account}:(OI)(CI)F"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        else:
            directory.chmod(0o700)
    return path


def local_url(value, *, restore=False):
    url = make_url(value)
    database = url.database or ""
    valid_name = re.fullmatch(r"carmencita_recovery_[a-f0-9]{12,32}", database) if restore else (
        database == "carmencita_dev" or re.fullmatch(r"carmencita_test_[a-f0-9]{12,32}", database)
    )
    if url.drivername != "postgresql+psycopg" or url.host not in {"localhost", "127.0.0.1"} or url.port != 55432 or not valid_name:
        raise ValueError("This procedure is restricted to isolated local PostgreSQL and new recovery targets.")
    return url


def file_hash(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Recovery files must be regular files.")
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _postgres(tool, url, arguments):
    executable = shutil.which(tool)
    if not executable:
        raise RuntimeError("A compatible native PostgreSQL utility is required.")
    # Never pass passwords/DSNs in argv or inherit unrelated PostgreSQL routing.
    env = {key: value for key, value in os.environ.items() if not key.startswith("PG")}
    env.update(PGHOST=url.host, PGPORT=str(url.port), PGUSER=url.username or "", PGPASSWORD=url.password or "",
               PGDATABASE=url.database, PGCONNECT_TIMEOUT="5", PGOPTIONS="-c statement_timeout=120000")
    try:
        subprocess.run([executable, *arguments], env=env, check=True, timeout=180,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (subprocess.SubprocessError, OSError):
        raise RuntimeError("The native PostgreSQL operation did not complete successfully.") from None


def table_counts(session):
    names = inspect(session.connection()).get_table_names()
    if any(not re.fullmatch(r"[a-z][a-z0-9_]*", name) for name in names):
        raise ValueError("Unexpected table identifier.")
    return {name: session.scalar(text(f'SELECT count(*) FROM "{name}"')) for name in sorted(names)}


def artifact_references(session):
    rows = session.execute(text(
        "SELECT object_key,sha256 FROM receipt_files UNION ALL "
        "SELECT object_key,sha256 FROM receipt_file_versions UNION ALL "
        "SELECT object_key,sha256 FROM claim_attachments"
    ))
    result = {}
    for key, digest in rows:
        if not re.fullmatch(r"[a-f0-9]{64}", key) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Invalid private artifact reference.")
        if key in result and result[key] != digest:
            raise ValueError("Conflicting artifact integrity metadata.")
        result[key] = digest
    return result


def backup_bundle(session: Session, store, directory: Path) -> BundleManifest:
    url = local_url(session.get_bind().url)
    if session.in_transaction():
        raise ValueError("Backup requires a fresh session for a consistent exported snapshot.")
    directory = private_directory(directory)
    if any(directory.iterdir()):
        raise ValueError("A backup bundle must use a new empty directory.")
    objects = private_directory(directory / "objects")
    with session.begin():
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        snapshot = session.scalar(text("SELECT pg_export_snapshot()"))
        snapshot_at = session.scalar(text("SELECT transaction_timestamp()"))
        counts, references = table_counts(session), artifact_references(session)
        schema_version = session.scalar(text("SELECT max(version) FROM schema_version"))
        _postgres("pg_dump", url, ["--format=custom", "--no-owner", "--no-acl", "--lock-wait-timeout=5s",
                                  f"--snapshot={snapshot}", f"--file={directory / 'database.dump'}"])
        for key, digest in references.items():
            content = verified_bytes(store, key, digest)
            with (objects / key).open("xb") as target:
                target.write(content)
    manifest = BundleManifest(snapshot_at=snapshot_at, completed_at=datetime.now(UTC), schema_version=schema_version,
                              database_sha256=file_hash(directory / "database.dump"), table_counts=counts, artifacts=references)
    # Only this final manifest marks the bundle as complete.
    with (directory / "manifest.json").open("x", encoding="utf-8") as target:
        target.write(manifest.model_dump_json(indent=2))
    return manifest


def validate_bundle(directory: Path) -> BundleManifest:
    directory = directory.resolve()
    if not directory.is_relative_to(recovery_root().resolve()):
        raise ValueError("The bundle must be in the private recovery root.")
    manifest_path = directory / "manifest.json"
    if manifest_path.is_symlink() or manifest_path.stat().st_size > 2_000_000:
        raise ValueError("Invalid recovery manifest.")
    manifest = BundleManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    if any(not re.fullmatch(r"[a-z][a-z0-9_]*", name) or count < 0 for name, count in manifest.table_counts.items()):
        raise ValueError("Invalid table verification metadata.")
    if file_hash(directory / "database.dump") != manifest.database_sha256:
        raise ValueError("Database dump integrity check failed.")
    for key, digest in manifest.artifacts.items():
        if not re.fullmatch(r"[a-f0-9]{64}", key) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Invalid artifact verification metadata.")
        if file_hash(directory / "objects" / key) != digest:
            raise ValueError("Private object integrity check failed.")
    return manifest


def record_report(report: dict) -> Path:
    directory = private_directory(recovery_root() / "reports")
    path = directory / ("recovery-" + secrets.token_hex(8) + ".json")
    with path.open("x", encoding="utf-8") as target:
        json.dump(report, target, indent=2)
    return path


def restore_bundle(directory: Path, target_url, target_store) -> dict:
    start = perf_counter()
    manifest = validate_bundle(directory)
    url = local_url(target_url, restore=True)
    root = private_directory(target_store.root)
    if any(root.iterdir()):
        raise ValueError("Restore requires a new empty private object directory.")
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            if inspect(connection).get_table_names() or inspect(connection).get_view_names():
                raise ValueError("Restore never overwrites an existing schema.")
        _postgres("pg_restore", url, ["--no-owner", "--no-acl", "--exit-on-error", "--single-transaction",
                                     f"--dbname={url.database}", str(directory.resolve() / "database.dump")])
        for key in manifest.artifacts:
            # Keep opaque keys because the restored database references them.
            with (root / key).open("xb") as target, (directory / "objects" / key).open("rb") as source:
                shutil.copyfileobj(source, target)
        with Session(engine) as session:
            if table_counts(session) != manifest.table_counts or artifact_references(session) != manifest.artifacts:
                raise ValueError("Restored data verification failed.")
            if session.scalar(text("SELECT max(version) FROM schema_version")) != manifest.schema_version:
                raise ValueError("Restored schema verification failed.")
            for key, digest in manifest.artifacts.items():
                verified_bytes(target_store, key, digest)
        return {
            "status": "VERIFIED_LOCAL_RESTORE", "completedAt": datetime.now(UTC).isoformat(),
            "restoreAndVerificationSeconds": round(perf_counter() - start, 6),
            "snapshotAgeSecondsNotGuaranteedRpo": max(0, (datetime.now(UTC) - manifest.snapshot_at).total_seconds()),
            "verifiedTables": len(manifest.table_counts), "verifiedObjects": len(manifest.artifacts),
            "schemaVersion": manifest.schema_version, "productionSlaCertified": False,
        }
    finally:
        engine.dispose()
