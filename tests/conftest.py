from collections.abc import Iterator

import pytest

from app.core.config import get_settings


@pytest.fixture(autouse=True)
def isolated_security_configuration() -> Iterator[None]:
    """Tests must not depend on a developer's private .env or signing key."""
    with pytest.MonkeyPatch.context() as configuration:
        configuration.setenv("ENVIRONMENT", "test")
        configuration.setenv("JWT_SECRET_KEY", "synthetic-test-signing-key-not-for-production")
        configuration.setenv("SECRET_KEY", "synthetic-test-signing-key-not-for-production")
        configuration.setenv("REFRESH_COOKIE_SECURE", "true")
        configuration.setenv("REFRESH_COOKIE_NAME", "refresh_token")
        configuration.setenv("REFRESH_COOKIE_SAME_SITE", "lax")
        configuration.setenv("REDIS_URL", "redis://localhost:6379/0")
        get_settings.cache_clear()
        try:
            yield
        finally:
            get_settings.cache_clear()
