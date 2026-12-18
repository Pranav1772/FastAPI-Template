"""What gets sent, and when. Called by other modules' services *after* they
commit, so a rolled-back change never sends mail.

Queuing never fails the caller: if the broker is down the error is logged
and the request still succeeds.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.modules.notifications.tasks import send_email_task
from app.modules.notifications.templates import EmailTemplate

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EmailJob:
    to: str
    template: EmailTemplate
    # JSON-serialisable values only: this travels through the broker.
    context: dict[str, str] = field(default_factory=dict)


EnqueueEmail = Callable[[EmailJob], Awaitable[None]]


async def enqueue_email(job: EmailJob) -> None:
    """Publish to the `emails` queue. `.delay()` does blocking network I/O, so
    it runs in a thread; `to_thread` copies context vars, so the request id
    still reaches the message headers."""
    await asyncio.to_thread(send_email_task.delay, job.to, job.template.value, job.context)


class NotificationService:
    def __init__(self, enqueue: EnqueueEmail = enqueue_email) -> None:
        self._enqueue = enqueue

    async def send_welcome(self, *, email: str, full_name: str | None) -> None:
        await self._queue(EmailJob(email, EmailTemplate.WELCOME, {"full_name": full_name or ""}))

    async def send_password_changed(self, *, email: str, full_name: str | None) -> None:
        changed_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        await self._queue(
            EmailJob(
                email,
                EmailTemplate.PASSWORD_CHANGED,
                {"full_name": full_name or "", "changed_at": changed_at},
            )
        )

    async def _queue(self, job: EmailJob) -> None:
        try:
            await self._enqueue(job)
        except Exception:
            logger.exception("Could not queue email", extra={"template": job.template.value})
