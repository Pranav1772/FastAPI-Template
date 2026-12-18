"""Test data builders for users."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.modules.users.models import User

DEFAULT_PASSWORD = "S3cure-password!"


def unique_email() -> str:
    return f"user-{uuid.uuid4().hex[:10]}@example.com"


def user_create_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "email": unique_email(),
        "password": DEFAULT_PASSWORD,
        "full_name": "Test User",
    }
    payload.update(overrides)
    return payload


async def create_user(session: AsyncSession, **overrides: Any) -> User:
    """Insert a user directly (bypassing the API) and return it."""
    password = overrides.pop("password", DEFAULT_PASSWORD)
    user = User(
        email=overrides.pop("email", unique_email()),
        full_name=overrides.pop("full_name", "Test User"),
        hashed_password=hash_password(password),
        **overrides,
    )
    session.add(user)
    await session.flush()
    await session.refresh(user)
    return user
