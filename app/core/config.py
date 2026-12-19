"""Application settings.

Each concern has its own settings group with its own env prefix. The root
`Settings` object composes them, so code reads `settings.db.url`,
`settings.log.level`, and so on. Use `get_settings()` (cached) everywhere.
"""

from functools import lru_cache
from typing import Literal, Self

from pydantic import BaseModel, EmailStr, Field, SecretStr, field_validator, model_validator
from pydantic_settings import SettingsConfigDict
from sqlalchemy.engine import URL

from app.core.email_config import DEV_SMTP_HOST, EmailSettings
from app.core.logging_config import LogSettings
from app.core.settings_base import EnvSettings

Environment = Literal["local", "dev", "test", "staging", "prod"]


class AppSettings(EnvSettings):
    model_config = SettingsConfigDict(env_prefix="APP_")

    env: Environment = "local"
    name: str = "FastAPI Template"
    version: str = "0.1.0"
    debug: bool = False
    docs_enabled: bool = True
    api_v1_prefix: str = "/api/v1"
    # Which process this is (api | worker | scheduler | ...). Set per compose
    # service; used in log lines and as the caller name in internal API calls.
    service_name: str = Field(default="api", validation_alias="SERVICE_NAME")
    cors_origins: list[str] = Field(default_factory=list)
    # Base URL of the web client; used for links in emails.
    frontend_url: str = "http://localhost:3000"

    @property
    def is_production(self) -> bool:
        return self.env == "prod"


class DatabaseSettings(EnvSettings):
    model_config = SettingsConfigDict(env_prefix="DB_")

    host: str = "db"
    port: int = 5432
    user: str = "app"
    password: SecretStr = SecretStr("app")
    name: str = "app"
    echo: bool = False
    pool_size: int = 10
    max_overflow: int = 20

    @property
    def url(self) -> URL:
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.user,
            password=self.password.get_secret_value(),
            host=self.host,
            port=self.port,
            database=self.name,
        )


class RedisSettings(EnvSettings):
    model_config = SettingsConfigDict(env_prefix="REDIS_")

    url: str = "redis://redis:6379/0"


class CelerySettings(EnvSettings):
    """Worker + beat. Broker and results use their own Redis databases so a
    `FLUSHDB` on the app cache (db 0) never drops queued jobs.

    CELERY_BROKER_URL / CELERY_RESULT_BACKEND are also read by Celery itself,
    which gives them priority over code; using the same names keeps both in step."""

    model_config = SettingsConfigDict(env_prefix="CELERY_")

    broker_url: str = "redis://redis:6379/1"
    result_backend: str = "redis://redis:6379/2"
    result_expires_seconds: int = Field(default=3600, ge=60)
    # Hard limit kills the task; soft limit raises SoftTimeLimitExceeded first.
    task_time_limit_seconds: int = Field(default=300, ge=1)
    task_soft_time_limit_seconds: int = Field(default=240, ge=1)


# Dev-only fallback so the stack starts without configuration. Rejected in staging/prod.
INSECURE_DEV_SECRET = "insecure-dev-secret-change-me-0123456789abcdef"
INSECURE_DEV_INTERNAL_SECRET = "insecure-dev-internal-secret-change-me-0123456789"


class AuthSettings(EnvSettings):
    model_config = SettingsConfigDict(env_prefix="AUTH_")

    jwt_secret_key: SecretStr = SecretStr(INSECURE_DEV_SECRET)
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    jwt_issuer: str = "fastapi-template"
    jwt_audience: str = "fastapi-template-api"
    access_token_expire_minutes: int = Field(default=15, ge=1)
    refresh_token_expire_days: int = Field(default=7, ge=1)

    # Created by `python -m app.cli bootstrap` (run by the migrate service) if set.
    first_superuser_email: EmailStr | None = None
    first_superuser_password: SecretStr | None = None

    @field_validator("jwt_secret_key")
    @classmethod
    def _secret_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("AUTH_JWT_SECRET_KEY must be at least 32 characters")
        return value


class InternalSettings(EnvSettings):
    """Service-to-service calls (worker -> api) over the internal Docker network.

    Callers send a short-lived JWT signed with `secret_key`, a different key
    from user tokens, so a user token can never open an internal endpoint.
    """

    model_config = SettingsConfigDict(env_prefix="INTERNAL_")

    api_url: str = "http://api:8000"
    secret_key: SecretStr = SecretStr(INSECURE_DEV_INTERNAL_SECRET)
    token_ttl_seconds: int = Field(default=60, ge=5, le=3600)
    # Service names allowed to call /internal (the `sub` of the service token).
    allowed_callers: list[str] = Field(default_factory=lambda: ["worker", "scheduler"])
    timeout_seconds: float = Field(default=10, gt=0)

    @field_validator("secret_key")
    @classmethod
    def _secret_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("INTERNAL_SECRET_KEY must be at least 32 characters")
        return value


class HttpClientSettings(EnvSettings):
    """Defaults for outbound calls to third-party APIs (app/core/http_client.py).

    Not used for calls between our own containers; see InternalSettings."""

    model_config = SettingsConfigDict(env_prefix="HTTP_CLIENT_")

    timeout_seconds: float = Field(default=10, gt=0)
    connect_timeout_seconds: float = Field(default=5, gt=0)
    # Extra attempts after the first one, for failures that are safe to retry.
    max_retries: int = Field(default=2, ge=0, le=10)
    # Exponential backoff: ~backoff, 2x, 4x ... capped at backoff_max, with jitter.
    backoff_seconds: float = Field(default=0.5, ge=0)
    backoff_max_seconds: float = Field(default=10, ge=0)
    # Honour HTTP(S)_PROXY / NO_PROXY and SSL_CERT_FILE (the image points it at
    # the system CA bundle, which includes any corporate CA from docker/certs/).
    trust_env: bool = True
    # Python 3.13+ rejects certificates that break some RFC 5280 rules. TLS-inspecting
    # corporate proxies often issue such certificates; set false on those machines only.
    # The certificate chain and hostname are verified either way.
    x509_strict: bool = True
    user_agent: str = "fastapi-template"


class AISettings(EnvSettings):
    """Model-agnostic LLM settings (app/core/ai). Each project picks its own
    provider and model; nothing AI-related runs while `provider` is empty."""

    model_config = SettingsConfigDict(env_prefix="AI_")

    # A registered name (openai_compatible, echo, fake) or "package.module:factory"
    # for a custom adapter. Empty = AI is off; calls raise AIDisabledError.
    provider: str = ""
    model: str = ""
    # For openai_compatible: e.g. https://api.openai.com/v1, http://ollama:11434/v1
    base_url: str = ""
    api_key: SecretStr | None = None
    # Generation is slow; this replaces HTTP_CLIENT_TIMEOUT_SECONDS for AI calls.
    timeout_seconds: float = Field(default=120, gt=0)
    max_tokens: int = Field(default=1024, ge=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    # How structured output is requested from openai_compatible servers:
    # json_schema (strict schema), json_object (any JSON), or prompt (instructions only).
    structured_output_mode: Literal["json_schema", "json_object", "prompt"] = "json_schema"
    # Extra tries when a model's JSON does not match the expected schema.
    structured_output_retries: int = Field(default=1, ge=0, le=5)

    @field_validator("api_key", mode="before")
    @classmethod
    def _empty_key_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @property
    def enabled(self) -> bool:
        return bool(self.provider)


def _is_dev_secret(secret: SecretStr) -> bool:
    value = secret.get_secret_value()
    return value in (INSECURE_DEV_SECRET, INSECURE_DEV_INTERNAL_SECRET) or value.startswith(
        "change-me"
    )


class Settings(BaseModel):
    app: AppSettings = Field(default_factory=AppSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    log: LogSettings = Field(default_factory=LogSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    celery: CelerySettings = Field(default_factory=CelerySettings)
    email: EmailSettings = Field(default_factory=EmailSettings)
    internal: InternalSettings = Field(default_factory=InternalSettings)
    http: HttpClientSettings = Field(default_factory=HttpClientSettings)
    ai: AISettings = Field(default_factory=AISettings)

    @model_validator(mode="after")
    def _no_dev_secrets_in_deployed_envs(self) -> Self:
        if self.app.env not in ("staging", "prod"):
            return self
        if _is_dev_secret(self.auth.jwt_secret_key):
            raise ValueError(f"AUTH_JWT_SECRET_KEY must be set when APP_ENV={self.app.env}")
        if _is_dev_secret(self.internal.secret_key):
            raise ValueError(f"INTERNAL_SECRET_KEY must be set when APP_ENV={self.app.env}")
        if self.internal.secret_key == self.auth.jwt_secret_key:
            raise ValueError("INTERNAL_SECRET_KEY must differ from AUTH_JWT_SECRET_KEY")
        return self

    @model_validator(mode="after")
    def _real_smtp_in_deployed_envs(self) -> Self:
        if (
            self.app.env in ("staging", "prod")
            and self.email.enabled
            and self.email.smtp_host == DEV_SMTP_HOST
        ):
            raise ValueError(
                f"EMAIL_SMTP_HOST must point at a real SMTP server when APP_ENV={self.app.env} "
                "(or set EMAIL_ENABLED=false)"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
