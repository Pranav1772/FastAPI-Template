"""Database access for users. No business rules here, and no commits:
repositories flush, services decide when to commit."""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self.session.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        return await self.session.scalar(select(User).where(User.email == email.lower()))

    async def list_paginated(self, *, offset: int, limit: int) -> tuple[Sequence[User], int]:
        total = await self.session.scalar(select(func.count()).select_from(User)) or 0
        result = await self.session.scalars(
            select(User).order_by(User.created_at.desc(), User.id).offset(offset).limit(limit)
        )
        return result.all(), total

    async def count(self, *, active: bool | None = None) -> int:
        stmt = select(func.count()).select_from(User)
        if active is not None:
            stmt = stmt.where(User.is_active.is_(active))
        return await self.session.scalar(stmt) or 0

    async def add(self, user: User) -> User:
        self.session.add(user)
        await self.session.flush()
        return user

    async def delete(self, user: User) -> None:
        await self.session.delete(user)
        await self.session.flush()
