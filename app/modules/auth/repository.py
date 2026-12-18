import uuid
from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import RefreshToken


class RefreshTokenRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_hash(
        self, token_hash: str, *, for_update: bool = False
    ) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        if for_update:
            # Serialises concurrent refreshes of the same token.
            stmt = stmt.with_for_update()
        return await self.session.scalar(stmt)

    async def count_active(self, *, now: datetime) -> int:
        """Unrevoked, unexpired tokens: roughly, signed-in sessions."""
        return (
            await self.session.scalar(
                select(func.count())
                .select_from(RefreshToken)
                .where(RefreshToken.revoked_at.is_(None), RefreshToken.expires_at > now)
            )
            or 0
        )

    async def add(self, token: RefreshToken) -> RefreshToken:
        self.session.add(token)
        await self.session.flush()
        return token

    async def revoke_family(self, family_id: uuid.UUID, *, now: datetime) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    async def revoke_all_for_user(self, user_id: uuid.UUID, *, now: datetime) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    async def delete_expired(self, *, before: datetime) -> int:
        """Delete tokens that expired before `before`; returns how many.
        Revoked-but-unexpired rows are kept: they power reuse detection."""
        result = cast(
            CursorResult[Any],
            await self.session.execute(
                delete(RefreshToken).where(RefreshToken.expires_at < before)
            ),
        )
        return result.rowcount or 0
