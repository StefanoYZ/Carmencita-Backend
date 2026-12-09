import pytest
from pydantic import SecretStr

from app.core.config import Settings


def test_local_origins_are_explicit_and_do_not_allow_arbitrary_hosts() -> None:
    settings = Settings(_env_file=None)
    assert settings.is_allowed_browser_origin("http://localhost:5173")
    assert settings.is_allowed_browser_origin("http://127.0.0.1:5173")
    assert not settings.is_allowed_browser_origin("https://untrusted.example")
    assert not settings.is_allowed_browser_origin("http://localhost:9999")


def test_production_cannot_disable_secure_refresh_cookies() -> None:
    settings = Settings(
        _env_file=None,
        environment="production",
        jwt_secret_key=SecretStr("synthetic-test-signing-key-not-for-production"),
        refresh_cookie_secure=False,
    )
    with pytest.raises(ValueError, match="Secure"):
        settings.validate_security_settings()


def test_cross_site_cookie_configuration_always_requires_secure() -> None:
    settings = Settings(
        _env_file=None,
        jwt_secret_key=SecretStr("synthetic-test-signing-key-not-for-production"),
        refresh_cookie_secure=False,
        refresh_cookie_same_site="none",
    )
    with pytest.raises(ValueError, match="Secure"):
        settings.validate_security_settings()
