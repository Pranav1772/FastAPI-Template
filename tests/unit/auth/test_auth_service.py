"""AuthService with mocked repositories and denylist: no database or Redis."""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.core.config import AuthSettings
from app.core.exceptions import UnauthorizedError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    hash_token,
)
from app.modules.auth.denylist import TokenDenylist
from app.modules.auth.models import RefreshToken
from app.modules.auth.repository import RefreshTokenRepository
from app.modules.auth.service import AuthService
from app.modules.users.models import User
from app.modules.users.repository import UserRepository

SETTINGS = AuthSettings(jwt_secret_key="unit-test-secret-key-0123456789abcdef")  # type: ignore[arg-type]
PASSWORD = "S3cure-password!"


@pytest.fixture
def users() -> AsyncMock:
    return AsyncMock(spec=UserRepository)


@pytest.fixture
def refresh_tokens() -> AsyncMock:
    repo = AsyncMock(spec=RefreshTokenRepository)

    async def _add(token: RefreshToken) -> RefreshToken:
        token.id = uuid.uuid4()
        return token

    repo.add.side_effect = _add
    return repo


@pytest.fixture
def denylist() -> AsyncMock:
    return AsyncMock(spec=TokenDenylist)


@pytest.fixture
def session() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def service(
    session: AsyncMock, users: AsyncMock, refresh_tokens: AsyncMock, denylist: AsyncMock
) -> AuthService:
    return AuthService(session, SETTINGS, denylist, users=users, refresh_tokens=refresh_tokens)


def make_user(**overrides: object) -> User:
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "email": "alice@example.com",
        "hashed_password": hash_password(PASSWORD),
        "is_active": True,
        "is_superuser": False,
    }
    return User(**(defaults | overrides))


def make_stored_token(user: User, **overrides: object) -> RefreshToken:
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "user_id": user.id,
        "token_hash": hash_token("raw"),
        "family_id": uuid.uuid4(),
        "scopes": "me",
        "expires_at": datetime.now(UTC) + timedelta(days=1),
        "revoked_at": None,
    }
    return RefreshToken(**(defaults | overrides))


# ── login ───────────────────────────────────────────────────────────────


async def test_login_valid_credentials_issues_tokens_and_stores_hash_only(
    service: AuthService, users: AsyncMock, refresh_tokens: AsyncMock, session: AsyncMock
) -> None:
    user = make_user()
    users.get_by_email.return_value = user

    response = await service.login(user.email, PASSWORD)

    claims = decode_access_token(response.access_token, SETTINGS)
    assert claims.subject == str(user.id)
    assert claims.scopes == {"me"}
    stored: RefreshToken = refresh_tokens.add.await_args.args[0]
    assert stored.token_hash == hash_token(response.refresh_token)
    assert stored.token_hash != response.refresh_token
    session.commit.assert_awaited_once()


async def test_login_unknown_email_raises_invalid_credentials(
    service: AuthService, users: AsyncMock
) -> None:
    users.get_by_email.return_value = None

    with pytest.raises(UnauthorizedError) as exc_info:
        await service.login("ghost@example.com", PASSWORD)

    assert exc_info.value.code == "invalid_credentials"


async def test_login_wrong_password_raises_invalid_credentials(
    service: AuthService, users: AsyncMock, refresh_tokens: AsyncMock
) -> None:
    users.get_by_email.return_value = make_user()

    with pytest.raises(UnauthorizedError) as exc_info:
        await service.login("alice@example.com", "wrong-password")

    assert exc_info.value.code == "invalid_credentials"
    refresh_tokens.add.assert_not_awaited()


# ── refresh ─────────────────────────────────────────────────────────────


async def test_refresh_valid_token_rotates_and_links_replacement(
    service: AuthService, users: AsyncMock, refresh_tokens: AsyncMock
) -> None:
    user = make_user()
    stored = make_stored_token(user)
    users.get_by_id.return_value = user
    refresh_tokens.get_by_hash.return_value = stored

    response = await service.refresh("raw")

    assert stored.revoked_at is not None
    replacement: RefreshToken = refresh_tokens.add.await_args.args[0]
    assert stored.replaced_by_id == replacement.id
    assert replacement.family_id == stored.family_id
    assert response.refresh_token != "raw"


async def test_refresh_revoked_token_revokes_family(
    service: AuthService, users: AsyncMock, refresh_tokens: AsyncMock, session: AsyncMock
) -> None:
    user = make_user()
    stored = make_stored_token(user, revoked_at=datetime.now(UTC))
    refresh_tokens.get_by_hash.return_value = stored

    with pytest.raises(UnauthorizedError) as exc_info:
        await service.refresh("raw")

    assert exc_info.value.code == "refresh_token_reused"
    refresh_tokens.revoke_family.assert_awaited_once()
    assert refresh_tokens.revoke_family.await_args.args[0] == stored.family_id
    session.commit.assert_awaited_once()
    refresh_tokens.add.assert_not_awaited()


async def test_refresh_expired_token_raises(
    service: AuthService, refresh_tokens: AsyncMock
) -> None:
    stored = make_stored_token(make_user(), expires_at=datetime.now(UTC) - timedelta(seconds=1))
    refresh_tokens.get_by_hash.return_value = stored

    with pytest.raises(UnauthorizedError) as exc_info:
        await service.refresh("raw")

    assert exc_info.value.code == "refresh_token_expired"


# ── logout ──────────────────────────────────────────────────────────────


async def test_logout_denylists_access_token_until_expiry(
    service: AuthService, denylist: AsyncMock
) -> None:
    _, claims = create_access_token(str(uuid.uuid4()), ["me"], SETTINGS)

    await service.logout(claims, None)

    denylist.add.assert_awaited_once_with(claims.jti, claims.expires_at)


async def test_logout_ignores_refresh_token_of_another_user(
    service: AuthService, refresh_tokens: AsyncMock
) -> None:
    refresh_tokens.get_by_hash.return_value = make_stored_token(make_user())
    _, claims = create_access_token(str(uuid.uuid4()), ["me"], SETTINGS)

    await service.logout(claims, "raw")

    refresh_tokens.revoke_family.assert_not_awaited()
