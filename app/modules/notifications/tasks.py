"""Email delivery jobs (queue: emails)."""

import logging
import smtplib

from app.core.config import get_settings
from app.modules.notifications.sender import OutgoingEmail, get_email_sender
from app.modules.notifications.templates import EmailTemplate, render_email
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    name="notifications.send_email",
    # Network and temporary SMTP failures: retry with exponential backoff
    # (waits of up to 1, 2, 4, 8, 15 minutes; jitter picks a random point below each).
    autoretry_for=(smtplib.SMTPException, OSError),
    # A rejected address will not start working on retry.
    dont_autoretry_for=(smtplib.SMTPRecipientsRefused,),
    retry_backoff=60,
    retry_backoff_max=900,
    retry_jitter=True,
    max_retries=5,
)
def send_email_task(to: str, template: str, context: dict[str, str]) -> None:
    """Renders at send time, so template fixes apply to queued mail too.
    The recipient is not logged (personal data)."""
    rendered = render_email(EmailTemplate(template), context)
    get_email_sender(get_settings().email).send(
        OutgoingEmail(to=to, subject=rendered.subject, text=rendered.text, html=rendered.html)
    )
    logger.info("Email sent", extra={"template": template})
