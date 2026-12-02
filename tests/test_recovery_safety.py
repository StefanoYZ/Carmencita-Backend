import pytest

from app.core.recovery import local_url


@pytest.mark.parametrize("dsn", [
    "postgresql+psycopg://user:synthetic@cloud.example.invalid:55432/carmencita_dev",
    "postgresql+psycopg://user:synthetic@localhost:5432/carmencita_dev",
    "postgresql+psycopg://user:synthetic@localhost:55432/legacy",
    "sqlite:///test.db",
])
def test_recovery_refuses_arbitrary_or_production_sources(dsn):
    with pytest.raises(ValueError):
        local_url(dsn)


def test_restore_target_must_be_explicit_disposable_name():
    with pytest.raises(ValueError):
        local_url("postgresql+psycopg://u:synthetic@127.0.0.1:55432/carmencita_dev",restore=True)
    assert local_url("postgresql+psycopg://u:synthetic@127.0.0.1:55432/carmencita_recovery_0123456789ab",restore=True)


def test_recovery_cli_is_dry_run_by_default(monkeypatch,capsys):
    from app.core.config import get_settings
    from scripts.recovery import main
    monkeypatch.setattr(get_settings(), "database_url", "postgresql+psycopg://u:synthetic@127.0.0.1:55432/carmencita_dev")
    monkeypatch.setattr("sys.argv", ["recovery", "restore"])
    main()
    assert '"mode": "DRY_RUN"' in capsys.readouterr().out
