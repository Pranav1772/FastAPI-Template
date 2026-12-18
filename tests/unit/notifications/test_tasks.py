import smtplib
from typing import Any
from unittest.mock import MagicMock, patch

from app.modules.notifications.sender import OutgoingEmail
from app.modules.notifications.tasks import send_email_task
from app.modules.notifications.templates import EmailTemplate


def test_send_email_task_renders_and_sends() -> None:
    sender = MagicMock()
    with patch("app.modules.notifications.tasks.get_email_sender", return_value=sender):
        send_email_task.apply(
            args=("a@example.com", EmailTemplate.WELCOME.value, {"full_name": "Alice"})
        ).get()

    (email,), _ = sender.send.call_args
    assert isinstance(email, OutgoingEmail)
    assert email.to == "a@example.com"
    assert "Welcome" in email.subject
    assert "Hi Alice," in email.text and email.html


def test_send_email_task_retry_policy() -> None:
    task: Any = send_email_task
    assert smtplib.SMTPException in task.autoretry_for
    assert smtplib.SMTPRecipientsRefused in task.dont_autoretry_for
