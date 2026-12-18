"""Email (SMTP) settings, shared by every process that sends mail.

Dev: the stack ships Mailpit, which accepts any mail on mailpit:1025 and shows
it at http://localhost:8025. Prod: point EMAIL_SMTP_* at your provider
(SES, SendGrid, Postmark, ...). EMAIL_ENABLED=false logs mail instead of sending it.
"""

from email.utils import formataddr
from typing import Literal, Self

from pydantic import EmailStr, Field, SecretStr, model_validator
from pydantic_settings import SettingsConfigDict

from app.core.settings_base import EnvSettings

DEV_SMTP_HOST = "mailpit"


class EmailSettings(EnvSettings):
    model_config = SettingsConfigDict(env_prefix="EMAIL_")

    enabled: bool = True
    smtp_host: str = DEV_SMTP_HOST
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    # none: plain (dev only) | starttls: upgrade on 587 | ssl: implicit TLS on 465
    security: Literal["none", "starttls", "ssl"] = "none"
    timeout_seconds: float = Field(default=10, gt=0)
    from_address: EmailStr = "no-reply@example.com"
    from_name: str = "FastAPI Template"

    @model_validator(mode="after")
    def _credentials_come_in_pairs(self) -> Self:
        if bool(self.smtp_username) != bool(self.smtp_password):
            raise ValueError("Set both EMAIL_SMTP_USERNAME and EMAIL_SMTP_PASSWORD, or neither")
        return self

    @property
    def sender(self) -> str:
        """The From header, e.g. `FastAPI Template <no-reply@example.com>`."""
        return formataddr((self.from_name, str(self.from_address)))
