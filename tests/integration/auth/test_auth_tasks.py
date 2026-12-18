import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import generate_refresh_token, hash_token
from app.modules.auth.models import RefreshToken
from app.modules.auth.tasks import purge_expired_refresh_tokens
from app.modules.users.models import User

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


async def _token(
    session: AsyncSession, user: User, *, expires_in: timedelta, revoked: bool = False
) -> RefreshToken:
    token = RefreshToken(
        user_id=user.id,
        token_hash=hash_token(generate_refresh_token()),
        family_id=uuid.uuid4(),
        expires_at=NOW + expires_in,
        revoked_at=NOW - timedelta(minutes=1) if revoked else None,
    )
    session.add(token)
    await session.flush()
    return token


async def test_purge_deletes_only_expired_tokens(db_session: AsyncSession, user: User) -> None:
    expired = await _token(db_session, user, expires_in=-timedelta(seconds=1))
    expired_revoked = await _token(db_session, user, expires_in=-timedelta(days=1), revoked=True)
    active = await _token(db_session, user, expires_in=timedelta(days=1))
    # Revoked but unexpired rows stay: refresh-token reuse detection needs them.
    revoked_active = await _token(db_session, user, expires_in=timedelta(days=1), revoked=True)

    deleted = await purge_expired_refresh_tokens(db_session, now=NOW)

    assert deleted == 2
    remaining = set(await db_session.scalars(select(RefreshToken.id)))
    assert remaining == {active.id, revoked_active.id}
    assert expired.id not in remaining and expired_revoked.id not in remaining


async def test_purge_with_nothing_to_delete(db_session: AsyncSession) -> None:
    assert await purge_expired_refresh_tokens(db_session, now=NOW) == 0
