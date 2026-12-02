"""Opt-in tests create their own database; never connect to arbitrary DATABASE_URL."""

import json
import os
from pathlib import Path
import secrets

import psycopg
from psycopg import sql
import pytest
from fastapi.testclient import TestClient
from redis import Redis

from app.core.config import get_settings
from app.core.database import get_engine, get_session_factory
from app.main import app
from scripts.apply_schema import apply_schema
from scripts.local_services import APP_USER, OWNER, PG_PORT, REDIS_PORT, ROOT
from scripts.provision_admin import provision_admin


@pytest.fixture(autouse=True)
def isolated_security_configuration():
    """Override the unit-test signing fixture only in this opt-in directory."""
    if os.environ.get("CARMENCITA_LOCAL_INTEGRATION") != "1":
        pytest.skip("Set CARMENCITA_LOCAL_INTEGRATION=1 after scripts.local_services --initialize.")
    yield


@pytest.fixture
def local_identity(request, tmp_path):
    if os.environ.get("CARMENCITA_LOCAL_INTEGRATION") != "1":
        pytest.skip("Isolated local services were not explicitly enabled.")
    credentials = json.loads(
        (Path(os.environ["LOCALAPPDATA"]) / "Carmencita/local-development/development-credentials.json")
        .read_text(encoding="utf-8")
    )
    database = f"carmencita_test_{secrets.token_hex(6)}"
    connection_options = dict(
        host="127.0.0.1", port=PG_PORT, dbname="postgres", user=OWNER,
        password=credentials["owner_password"], autocommit=True, connect_timeout=5,
    )
    with psycopg.connect(**connection_options) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(
            sql.Identifier(database), sql.Identifier(APP_USER),
        ))
    password = secrets.token_urlsafe(48)
    schema_dir = ROOT / "sql"
    schema_through = getattr(request, "param", None)
    if schema_through is not None:
        # Migration upgrade tests may explicitly start from an earlier version;
        # they still use the same randomized, disposable database boundary.
        assert isinstance(schema_through, int) and schema_through > 0
        schema_dir = tmp_path / "schema-before-upgrade"
        schema_dir.mkdir()
        for source in (ROOT / "sql").glob("*.sql"):
            if int(source.name.split("_", 1)[0]) <= schema_through:
                (schema_dir / source.name).write_bytes(source.read_bytes())
    with pytest.MonkeyPatch.context() as configuration:
        configuration.setenv("ENVIRONMENT", "development")
        configuration.setenv("DATABASE_URL", f"postgresql+psycopg://{APP_USER}:{credentials['database_password']}@127.0.0.1:{PG_PORT}/{database}")
        configuration.setenv("REDIS_URL", f"redis://:{credentials['redis_password']}@127.0.0.1:{REDIS_PORT}/14")
        configuration.setenv("REFRESH_COOKIE_SECURE", "false")
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_session_factory.cache_clear()
        try:
            apply_schema(schema_dir)
            provision_admin("testadmin", "000000001", "Administrador de integración", password)
            yield {"username": "testadmin", "password": password}
        finally:
            get_engine().dispose()
            get_engine.cache_clear()
            get_session_factory.cache_clear()
            get_settings.cache_clear()
            # DB 14 belongs exclusively to this isolated test setup. Delete only our key prefixes.
            with Redis(host="127.0.0.1", port=REDIS_PORT, password=credentials["redis_password"], db=14) as redis:
                for pattern in ("auth:*", "limits:login:*", "limits:public:*"):
                    for key in redis.scan_iter(match=pattern):
                        redis.delete(key)
            with psycopg.connect(**connection_options) as connection:
                connection.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))


@pytest.fixture
def real_client(local_identity):
    with TestClient(app, base_url="http://localhost") as client:
        yield client, local_identity
