from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.internal.schemas import StatsRead
from app.modules.auth.repository import RefreshTokenRepository
from app.modules.users.repository import UserRepository


class StatsService:
    def __init__(self, session: AsyncSession) -> None:
        self.users = UserRepository(session)
        self.refresh_tokens = RefreshTokenRepository(session)

    async def get_stats(self) -> StatsRead:
        return StatsRead(
            users_total=await self.users.count(),
            users_active=await self.users.count(active=True),
            refresh_tokens_active=await self.refresh_tokens.count_active(now=datetime.now(UTC)),
        )
