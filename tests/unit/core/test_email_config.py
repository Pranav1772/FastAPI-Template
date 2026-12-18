import pytest
from pydantic import SecretStr

from app.core.config import AppSettings, AuthSettings, InternalSettings, Settings
from app.core.email_config import EmailSettings


def _email(**values: object) -> EmailSettings:
    return EmailSettings(_env_file=None, **values)  # type: ignore[call-arg, arg-type]


def _prod_settings(email: EmailSettings) -> Settings:
    """Prod settings with valid secrets, so only the email rules are under test."""
    return Settings(
        app=AppSettings(env="prod"),
        auth=AuthSettings(jwt_secret_key=SecretStr("x" * 48)),
        internal=InternalSettings(_env_file=None, secret_key=SecretStr("y" * 48)),  # type: ignore[call-arg]
        email=email,
    )


def test_mailpit_is_rejected_in_prod() -> None:
    with pytest.raises(ValueError, match="EMAIL_SMTP_HOST must point at a real SMTP server"):
        _prod_settings(_email(enabled=True, smtp_host="mailpit"))


def test_real_smtp_host_is_accepted_in_prod() -> None:
    settings = _prod_settings(_email(enabled=True, smtp_host="smtp.example.com"))
    assert settings.email.smtp_host == "smtp.example.com"


def test_disabled_email_is_accepted_in_prod() -> None:
    _prod_settings(_email(enabled=False, smtp_host="mailpit"))


def test_sender_header() -> None:
    email = _email(from_name="Acme Support", from_address="help@acme.com")
    assert email.sender == "Acme Support <help@acme.com>"
