"""Business logic for users. Knows nothing about HTTP."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.security import hash_password, verify_password
from app.modules.auth.repository import RefreshTokenRepository
from app.modules.notifications.service import NotificationService
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import UserCreate, UserSelfUpdate, UserUpdate

EMAIL_TAKEN = "A user with this email already exists."

# Fields that are nullable in the request schemas but not in the database:
# an explicit `null` for them means "leave unchanged".
_NON_NULLABLE_UPDATE_FIELDS = ("email", "password", "is_active", "is_superuser")


class UserService:
    def __init__(
        self,
        session: AsyncSession,
        repository: UserRepository | None = None,
        refresh_tokens: RefreshTokenRepository | None = None,
        notifications: NotificationService | None = None,
    ) -> None:
        self.session = session
        self.repository = repository or UserRepository(session)
        self.refresh_tokens = refresh_tokens or RefreshTokenRepository(session)
        self.notifications = notifications or NotificationService()

    async def register(self, data: UserCreate) -> User:
        """Self-service sign-up: creates a regular user and sends a welcome email."""
        user = await self.create_user(data)
        await self.notifications.send_welcome(email=user.email, full_name=user.full_name)
        return user

    async def create_user(self, data: UserCreate, *, is_superuser: bool = False) -> User:
        if await self.repository.get_by_email(data.email):
            raise ConflictError(EMAIL_TAKEN, code="user_email_taken")

        user = User(
            email=data.email,
            full_name=data.full_name,
            hashed_password=hash_password(data.password),
            is_superuser=is_superuser,
        )
        await self.repository.add(user)
        await self._commit()
        await self.session.refresh(user)
        return user

    async def get_user(self, user_id: uuid.UUID) -> User:
        user = await self.repository.get_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found.", code="user_not_found")
        return user

    async def list_users(self, *, offset: int, limit: int) -> tuple[Sequence[User], int]:
        return await self.repository.list_paginated(offset=offset, limit=limit)

    async def update_user(self, user_id: uuid.UUID, data: UserUpdate) -> User:
        user = await self.get_user(user_id)
        return await self._apply_changes(user, data.model_dump(exclude_unset=True))

    async def update_me(self, user: User, data: UserSelfUpdate) -> User:
        changes = data.model_dump(exclude_unset=True)
        current_password = changes.pop("current_password", None)
        if changes.get("password") is not None and not (
            current_password and verify_password(current_password, user.hashed_password)
        ):
            raise BadRequestError(
                "The current password is missing or incorrect.",
                code="invalid_current_password",
            )
        return await self._apply_changes(user, changes)

    async def delete_user(self, user_id: uuid.UUID) -> None:
        user = await self.get_user(user_id)
        await self.repository.delete(user)  # refresh tokens go with it (ON DELETE CASCADE)
        await self._commit()

    async def _apply_changes(self, user: User, changes: dict[str, Any]) -> User:
        for field in _NON_NULLABLE_UPDATE_FIELDS:
            if field in changes and changes[field] is None:
                del changes[field]

        new_email = changes.get("email")
        if new_email and new_email != user.email and await self.repository.get_by_email(new_email):
            raise ConflictError(EMAIL_TAKEN, code="user_email_taken")

        # A new password or a disabled account ends every existing session.
        end_sessions = changes.get("is_active") is False
        # Notify the address on record *before* this change, in case an attacker
        # changes the email and the password together.
        previous_email = user.email
        password_changed = False
        if (password := changes.pop("password", None)) is not None:
            user.hashed_password = hash_password(password)
            end_sessions = password_changed = True
        for field, value in changes.items():
            setattr(user, field, value)
        if end_sessions:
            await self.refresh_tokens.revoke_all_for_user(user.id, now=datetime.now(UTC))

        await self._commit()
        await self.session.refresh(user)
        if password_changed:
            await self.notifications.send_password_changed(
                email=previous_email, full_name=user.full_name
            )
        return user

    async def _commit(self) -> None:
        try:
            await self.session.commit()
        except IntegrityError as exc:
            # Two requests raced past the email check; the unique index caught it.
            await self.session.rollback()
            raise ConflictError(EMAIL_TAKEN, code="user_email_taken") from exc
