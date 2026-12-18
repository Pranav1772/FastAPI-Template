"""Delivery. Sync on purpose: it runs inside Celery worker processes."""

import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Protocol

from app.core.email_config import EmailSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OutgoingEmail:
    to: str
    subject: str
    text: str
    html: str | None = None


class EmailSender(Protocol):
    def send(self, email: OutgoingEmail) -> None: ...


def build_message(email: OutgoingEmail, settings: EmailSettings) -> EmailMessage:
    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = email.to
    message["Subject"] = email.subject
    message["Date"] = formatdate(usegmt=True)
    message["Message-ID"] = make_msgid(domain=str(settings.from_address).rsplit("@", 1)[-1])
    message.set_content(email.text)
    if email.html:
        message.add_alternative(email.html, subtype="html")
    return message


class SmtpEmailSender:
    def __init__(self, settings: EmailSettings) -> None:
        self.settings = settings

    def send(self, email: OutgoingEmail) -> None:
        settings = self.settings
        message = build_message(email, settings)
        tls = ssl.create_default_context()
        smtp = (
            smtplib.SMTP_SSL(
                settings.smtp_host,
                settings.smtp_port,
                timeout=settings.timeout_seconds,
                context=tls,
            )
            if settings.security == "ssl"
            else smtplib.SMTP(
                settings.smtp_host, settings.smtp_port, timeout=settings.timeout_seconds
            )
        )
        with smtp:
            if settings.security == "starttls":
                smtp.starttls(context=tls)
            if settings.smtp_username and settings.smtp_password:
                smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            smtp.send_message(message)


class LoggingEmailSender:
    """Used when EMAIL_ENABLED=false: logs instead of sending."""

    def send(self, email: OutgoingEmail) -> None:
        logger.info("Email not sent (EMAIL_ENABLED=false)", extra={"subject": email.subject})


def get_email_sender(settings: EmailSettings) -> EmailSender:
    return SmtpEmailSender(settings) if settings.enabled else LoggingEmailSender()
