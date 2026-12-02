from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Carmencita Express Backend"
    api_prefix: str = "/api/v1"
    environment: Literal["development", "test", "production"] = "development"
    secret_key: SecretStr | None = None
    jwt_secret_key: SecretStr | None = None
    redis_url: str = "redis://localhost:6379/0"
    redis_timeout_seconds: int = Field(default=3, ge=1, le=30)
    readiness_timeout_seconds: int = Field(default=5, ge=1, le=10)
    resource_metrics_enabled: bool = False
    codecarbon_enabled: bool = False
    codecarbon_country_iso_code: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    login_failure_limit: int = Field(default=10, ge=1)
    login_failure_window_seconds: int = Field(default=900, ge=1)
    login_pause_seconds: int = Field(default=300, ge=1)
    public_quote_limit: int = Field(default=30, ge=1)
    public_quote_window_seconds: int = Field(default=60, ge=1)
    public_preregistration_limit: int = Field(default=10, ge=1)
    public_preregistration_window_seconds: int = Field(default=900, ge=1)
    public_payment_limit: int = Field(default=10, ge=1)
    public_payment_window_seconds: int = Field(default=900, ge=1)
    mercadopago_access_token: SecretStr | None = None
    mercadopago_webhook_secret: SecretStr | None = None
    mercadopago_sandbox_enabled: bool = False
    mercadopago_test_account_id: int | None = Field(default=None, ge=1)
    mercadopago_public_key: str | None = None
    mercadopago_notification_url: HttpUrl | None = None
    payment_webhook_tolerance_seconds: int = Field(default=300, ge=30, le=3600)
    access_token_ttl_seconds: int = 600
    refresh_token_ttl_seconds: int = 604800
    refresh_cookie_name: str = "refresh_token"
    refresh_cookie_secure: bool = True
    refresh_cookie_same_site: Literal["lax", "strict", "none"] = "lax"
    refresh_cookie_domain: str | None = None
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    database_url: str | None = None
    artifact_backend: Literal["local", "gcs"] = "local"
    artifact_bucket: str | None = None
    artifact_local_root: str | None = None
    sunat_beta_enabled: bool = False
    lycet_beta_contract_verified: bool = False
    groq_enabled: bool = False
    groq_api_key: SecretStr | None = None
    groq_model: str = Field(default="llama-3.3-70b-versatile",pattern=r"^[A-Za-z0-9/._-]{1,100}$")
    lycet_api_url: HttpUrl | None = None
    lycet_client_token: SecretStr | None = None
    sunat_company_json: SecretStr | None = None
    sunat_boleta_series: str | None = None
    sunat_factura_series: str | None = None
    reniec_api_url: HttpUrl | None = None
    reniec_api_token: SecretStr | None = None

    @field_validator("reniec_api_url", "lycet_api_url")
    @classmethod
    def require_https_provider(cls, value):
        if value is not None and (value.scheme != "https" or value.username or value.password):
            raise ValueError("RENIEC_API_URL debe utilizar HTTPS sin credenciales en la URL.")
        return value

    @field_validator("mercadopago_notification_url")
    @classmethod
    def require_https_notification(cls, value):
        if value is not None and (value.scheme != "https" or value.username or value.password):
            raise ValueError("La URL de notificación debe utilizar HTTPS sin credenciales.")
        return value

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def require_secure_secret_key(self) -> str:
        if (
            self.jwt_secret_key is not None
            and self.secret_key is not None
            and self.jwt_secret_key.get_secret_value() != self.secret_key.get_secret_value()
        ):
            raise ValueError("JWT_SECRET_KEY y SECRET_KEY no pueden contener valores diferentes.")
        configured = self.jwt_secret_key or self.secret_key
        if configured is None:
            raise ValueError("Se debe configurar JWT_SECRET_KEY antes de usar operaciones protegidas.")
        value = configured.get_secret_value()
        if len(value) < 32:
            raise ValueError("JWT_SECRET_KEY debe contener al menos 32 caracteres.")
        insecure_examples = {
            "change_me",
            "changeme",
            "password",
            "secret",
            "replace-with-at-least-32-random-characters",
        }
        if value.lower() in insecure_examples:
            raise ValueError("JWT_SECRET_KEY debe reemplazarse por un secreto aleatorio.")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]

    def is_allowed_browser_origin(self, origin: str | None) -> bool:
        if origin is None:
            return False
        normalized = origin.rstrip("/")
        return normalized in self.cors_origin_list

    def validate_security_settings(self) -> None:
        self.require_secure_secret_key()
        if self.refresh_cookie_same_site == "none" and not self.refresh_cookie_secure:
            raise ValueError("SameSite=None requiere cookies Secure.")
        if self.environment == "production" and not self.refresh_cookie_secure:
            raise ValueError("Las cookies de refresh deben usar Secure en producción.")
        parsed = urlsplit(self.redis_url)
        if parsed.scheme not in {"redis", "rediss"} or not parsed.hostname:
            raise ValueError("REDIS_URL debe usar redis:// o rediss:// e incluir un host.")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
