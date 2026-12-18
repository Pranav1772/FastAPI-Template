"""UserService with a mocked repository and session: no database needed."""

import uuid
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.security import hash_password, verify_password
from app.modules.auth.repository import RefreshTokenRepository
from app.modules.notifications.service import NotificationService
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import UserCreate, UserSelfUpdate, UserUpdate
from app.modules.users.service import UserService


@pytest.fixture
def repository() -> AsyncMock:
    repo = AsyncMock(spec=UserRepository)
    repo.add.side_effect = lambda user: user
    return repo


@pytest.fixture
def session() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def refresh_tokens() -> AsyncMock:
    return AsyncMock(spec=RefreshTokenRepository)


@pytest.fixture
def notifications() -> AsyncMock:
    return AsyncMock(spec=NotificationService)


@pytest.fixture
def service(
    session: AsyncMock, repository: AsyncMock, refresh_tokens: AsyncMock, notifications: AsyncMock
) -> UserService:
    return UserService(
        session, repository=repository, refresh_tokens=refresh_tokens, notifications=notifications
    )


def make_user(**overrides: object) -> User:
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "email": "existing@example.com",
        "hashed_password": hash_password("old-password"),
        "full_name": "Existing User",
        "is_active": True,
    }
    return User(**(defaults | overrides))


async def test_create_user_new_email_hashes_password_and_commits(
    service: UserService, repository: AsyncMock, session: AsyncMock
) -> None:
    repository.get_by_email.return_value = None

    user = await service.create_user(
        UserCreate(email="Alice@Example.com", password="S3cure-password!", full_name="Alice")
    )

    assert user.email == "alice@example.com"
    assert verify_password("S3cure-password!", user.hashed_password)
    repository.add.assert_awaited_once()
    session.commit.assert_awaited_once()


async def test_create_user_duplicate_email_raises_conflict(
    service: UserService, repository: AsyncMock, session: AsyncMock
) -> None:
    repository.get_by_email.return_value = make_user()

    with pytest.raises(ConflictError):
        await service.create_user(
            UserCreate(email="existing@example.com", password="S3cure-password!")
        )

    repository.add.assert_not_awaited()
    session.commit.assert_not_awaited()


async def test_get_user_missing_id_raises_not_found(
    service: UserService, repository: AsyncMock
) -> None:
    repository.get_by_id.return_value = None

    with pytest.raises(NotFoundError):
        await service.get_user(uuid.uuid4())


async def test_update_user_password_replaces_hash_and_ends_sessions(
    service: UserService, repository: AsyncMock, refresh_tokens: AsyncMock
) -> None:
    user = make_user()
    repository.get_by_id.return_value = user

    await service.update_user(user.id, UserUpdate(password="new-S3cure-password"))

    assert verify_password("new-S3cure-password", user.hashed_password)
    refresh_tokens.revoke_all_for_user.assert_awaited_once()


async def test_update_user_deactivate_ends_sessions(
    service: UserService, repository: AsyncMock, refresh_tokens: AsyncMock
) -> None:
    user = make_user()
    repository.get_by_id.return_value = user

    await service.update_user(user.id, UserUpdate(is_active=False))

    assert user.is_active is False
    refresh_tokens.revoke_all_for_user.assert_awaited_once()


async def test_update_user_name_only_keeps_sessions(
    service: UserService, repository: AsyncMock, refresh_tokens: AsyncMock
) -> None:
    user = make_user()
    repository.get_by_id.return_value = user

    await service.update_user(user.id, UserUpdate(full_name="Renamed"))

    refresh_tokens.revoke_all_for_user.assert_not_awaited()


async def test_update_me_password_with_wrong_current_password_raises(
    service: UserService, session: AsyncMock
) -> None:
    user = make_user()

    with pytest.raises(BadRequestError):
        await service.update_me(
            user, UserSelfUpdate(password="new-S3cure-password", current_password="nope")
        )

    session.commit.assert_not_awaited()


async def test_update_me_password_with_correct_current_password_succeeds(
    service: UserService,
) -> None:
    user = make_user()

    await service.update_me(
        user, UserSelfUpdate(password="new-S3cure-password", current_password="old-password")
    )

    assert verify_password("new-S3cure-password", user.hashed_password)


async def test_update_user_email_taken_raises_conflict(
    service: UserService, repository: AsyncMock
) -> None:
    user = make_user()
    repository.get_by_id.return_value = user
    repository.get_by_email.return_value = make_user(email="taken@example.com")

    with pytest.raises(ConflictError):
        await service.update_user(user.id, UserUpdate(email="taken@example.com"))


async def test_update_user_explicit_null_email_is_ignored(
    service: UserService, repository: AsyncMock
) -> None:
    user = make_user()
    repository.get_by_id.return_value = user

    await service.update_user(user.id, UserUpdate.model_validate({"email": None}))

    assert user.email == "existing@example.com"


async def test_delete_user_missing_id_raises_not_found(
    service: UserService, repository: AsyncMock
) -> None:
    repository.get_by_id.return_value = None

    with pytest.raises(NotFoundError):
        await service.delete_user(uuid.uuid4())

    repository.delete.assert_not_awaited()


# ── Notifications ──────────────────────────────────────────────────────


async def test_register_sends_welcome_email(
    service: UserService, repository: AsyncMock, notifications: AsyncMock
) -> None:
    repository.get_by_email.return_value = None

    await service.register(UserCreate(email="new@example.com", password="S3cure-password!"))

    notifications.send_welcome.assert_awaited_once_with(email="new@example.com", full_name=None)


async def test_admin_create_user_sends_no_email(
    service: UserService, repository: AsyncMock, notifications: AsyncMock
) -> None:
    repository.get_by_email.return_value = None

    await service.create_user(UserCreate(email="new@example.com", password="S3cure-password!"))

    notifications.send_welcome.assert_not_awaited()


async def test_password_change_notifies_the_previous_email(
    service: UserService, repository: AsyncMock, notifications: AsyncMock
) -> None:
    repository.get_by_email.return_value = None
    user = make_user()

    await service.update_me(
        user,
        UserSelfUpdate(
            email="attacker@example.com", password="new-password!", current_password="old-password"
        ),
    )

    notifications.send_password_changed.assert_awaited_once_with(
        email="existing@example.com", full_name="Existing User"
    )


async def test_profile_change_without_password_sends_no_email(
    service: UserService, notifications: AsyncMock
) -> None:
    await service.update_me(make_user(), UserSelfUpdate(full_name="Renamed"))

    notifications.send_password_changed.assert_not_awaited()
