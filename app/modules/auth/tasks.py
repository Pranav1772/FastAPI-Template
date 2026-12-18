"""Auth background jobs."""

import logging
from datetime import UTC, datetime

from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import task_session
from app.modules.auth.repository import RefreshTokenRepository
from app.worker.celery_app import celery_app
from app.worker.runner import run_async

logger = logging.getLogger(__name__)


async def purge_expired_refresh_tokens(
    session: AsyncSession, *, now: datetime | None = None
) -> int:
    deleted = await RefreshTokenRepository(session).delete_expired(before=now or datetime.now(UTC))
    await session.commit()
    return deleted


@celery_app.task(
    name="auth.purge_expired_refresh_tokens",
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    max_retries=3,
)
def purge_expired_refresh_tokens_task() -> int:
    """Scheduled hourly by beat (see app/worker/schedule.py). Idempotent."""

    async def _run() -> int:
        async with task_session() as session:
            return await purge_expired_refresh_tokens(session)

    deleted = run_async(_run())
    logger.info("Purged expired refresh tokens", extra={"deleted": deleted})
    return deleted
