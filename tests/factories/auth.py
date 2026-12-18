"""Build bearer headers without going through the login endpoint (fast)."""

from collections.abc import Iterable
from datetime import timedelta

from app.core.config import get_settings
from app.core.oauth2 import allowed_scopes
from app.core.security import create_access_token
from app.modules.users.models import User


def make_access_token(
    user: User,
    scopes: Iterable[str] | None = None,
    *,
    expires_delta: timedelta | None = None,
) -> str:
    granted = allowed_scopes(is_superuser=user.is_superuser) if scopes is None else scopes
    token, _ = create_access_token(
        str(user.id), granted, get_settings().auth, expires_delta=expires_delta
    )
    return token


def auth_headers(user: User, scopes: Iterable[str] | None = None) -> dict[str, str]:
    """Bearer header for `user` with every scope their role allows (or `scopes`)."""
    return {"Authorization": f"Bearer {make_access_token(user, scopes)}"}
