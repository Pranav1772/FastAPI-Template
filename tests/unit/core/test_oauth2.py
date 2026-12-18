import pytest

from app.core.config import AuthSettings, Settings
from app.core.exceptions import BadRequestError
from app.core.oauth2 import (
    SUPERUSER_SCOPES,
    USER_SCOPES,
    allowed_scopes,
    resolve_requested_scopes,
)


def test_allowed_scopes_regular_user_gets_only_me() -> None:
    assert allowed_scopes(is_superuser=False) == {"me"}


def test_allowed_scopes_superuser_gets_everything() -> None:
    assert allowed_scopes(is_superuser=True) == {"me", "users:read", "users:write"}


def test_resolve_no_scopes_requested_grants_all_allowed() -> None:
    assert resolve_requested_scopes([], SUPERUSER_SCOPES) == ["me", "users:read", "users:write"]


def test_resolve_subset_requested_grants_exactly_that() -> None:
    assert resolve_requested_scopes(["users:read"], SUPERUSER_SCOPES) == ["users:read"]


def test_resolve_disallowed_scope_raises_invalid_scope() -> None:
    with pytest.raises(BadRequestError) as exc_info:
        resolve_requested_scopes(["me", "users:write"], USER_SCOPES)

    assert exc_info.value.code == "invalid_scope"
    assert exc_info.value.details == {"invalid_scopes": ["users:write"]}


def test_short_jwt_secret_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least 32"):
        AuthSettings(jwt_secret_key="too-short")  # type: ignore[arg-type]


def test_default_jwt_secret_is_rejected_in_prod(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.delenv("AUTH_JWT_SECRET_KEY", raising=False)

    with pytest.raises(ValueError, match="AUTH_JWT_SECRET_KEY must be set"):
        Settings(auth=AuthSettings(_env_file=None))  # type: ignore[call-arg]
