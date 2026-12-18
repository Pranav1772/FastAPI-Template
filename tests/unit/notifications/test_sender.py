from unittest.mock import patch

import pytest
from pydantic import SecretStr, ValidationError

from app.core.email_config import EmailSettings
from app.modules.notifications.sender import (
    LoggingEmailSender,
    OutgoingEmail,
    SmtpEmailSender,
    build_message,
    get_email_sender,
)

EMAIL = OutgoingEmail(to="bob@example.com", subject="Hi", text="plain", html="<p>html</p>")


def _settings(**overrides: object) -> EmailSettings:
    # Explicit values so EMAIL_* env vars (e.g. in the test container) don't leak in.
    defaults: dict[str, object] = {
        "enabled": True,
        "smtp_host": "smtp.test",
        "smtp_port": 587,
        "from_address": "no-reply@acme.com",
        "from_name": "Acme",
    }
    return EmailSettings(_env_file=None, **(defaults | overrides))  # type: ignore[call-arg, arg-type]


def test_build_message_has_headers_and_both_parts() -> None:
    message = build_message(EMAIL, _settings())

    assert message["From"] == "Acme <no-reply@acme.com>"
    assert message["To"] == "bob@example.com"
    assert message["Subject"] == "Hi"
    assert message["Message-ID"].endswith("@acme.com>")
    assert [part.get_content_type() for part in message.iter_parts()] == [
        "text/plain",
        "text/html",
    ]


def test_build_message_text_only() -> None:
    text_only = OutgoingEmail(to="bob@example.com", subject="Hi", text="x")
    message = build_message(text_only, _settings())
    assert message.get_content_type() == "text/plain"


def test_smtp_starttls_with_login() -> None:
    settings = _settings(
        security="starttls", smtp_username="user", smtp_password=SecretStr("secret")
    )
    with patch("app.modules.notifications.sender.smtplib.SMTP") as smtp_cls:
        smtp = smtp_cls.return_value
        SmtpEmailSender(settings).send(EMAIL)

    smtp_cls.assert_called_once_with("smtp.test", 587, timeout=10)
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("user", "secret")
    smtp.send_message.assert_called_once()


def test_smtp_plain_without_credentials() -> None:
    with patch("app.modules.notifications.sender.smtplib.SMTP") as smtp_cls:
        smtp = smtp_cls.return_value
        SmtpEmailSender(_settings(security="none")).send(EMAIL)

    smtp.starttls.assert_not_called()
    smtp.login.assert_not_called()
    smtp.send_message.assert_called_once()


def test_smtp_implicit_ssl() -> None:
    with patch("app.modules.notifications.sender.smtplib.SMTP_SSL") as ssl_cls:
        SmtpEmailSender(_settings(security="ssl", smtp_port=465)).send(EMAIL)

    assert ssl_cls.call_args.args == ("smtp.test", 465)
    ssl_cls.return_value.send_message.assert_called_once()


def test_disabled_email_uses_the_logging_sender(caplog: pytest.LogCaptureFixture) -> None:
    sender = get_email_sender(_settings(enabled=False))
    assert isinstance(sender, LoggingEmailSender)
    with caplog.at_level("INFO"):
        sender.send(EMAIL)
    assert "Email not sent" in caplog.text
    assert isinstance(get_email_sender(_settings()), SmtpEmailSender)


def test_username_without_password_is_rejected() -> None:
    with pytest.raises(ValidationError, match="EMAIL_SMTP_USERNAME"):
        _settings(smtp_username="user")
