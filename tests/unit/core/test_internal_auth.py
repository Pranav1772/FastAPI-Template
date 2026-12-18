from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr

from app.core.config import AppSettings, AuthSettings, InternalSettings, Settings
from app.core.internal_auth import create_service_token, decode_service_token
from app.core.security import TokenExpiredError, TokenInvalidError, create_access_token

SETTINGS = InternalSettings(_env_file=None, secret_key=SecretStr("i" * 48))  # type: ignore[call-arg]


def test_round_trip() -> None:
    claims = decode_service_token(create_service_token("worker", SETTINGS), SETTINGS)

    assert claims.service == "worker"
    assert claims.expires_at - claims.issued_at == timedelta(seconds=SETTINGS.token_ttl_seconds)


def test_expired_token() -> None:
    old = datetime.now(UTC) - timedelta(minutes=10)
    with pytest.raises(TokenExpiredError):
        decode_service_token(create_service_token("worker", SETTINGS, now=old), SETTINGS)


def test_token_signed_with_another_key() -> None:
    other = InternalSettings(_env_file=None, secret_key=SecretStr("o" * 48))  # type: ignore[call-arg]
    with pytest.raises(TokenInvalidError):
        decode_service_token(create_service_token("worker", other), SETTINGS)


def test_user_access_token_is_not_a_service_token() -> None:
    auth = AuthSettings(jwt_secret_key=SETTINGS.secret_key)  # even with the same key
    token, _ = create_access_token("user-id", ["me"], auth)
    with pytest.raises(TokenInvalidError):
        decode_service_token(token, SETTINGS)


def test_long_lived_token_is_rejected() -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "worker",
            "type": "service",
            "iss": "fastapi-template-internal",
            "aud": "internal-api",
            "iat": now,
            "exp": now + timedelta(days=30),
        },
        SETTINGS.secret_key.get_secret_value(),
        algorithm="HS256",
    )
    with pytest.raises(TokenInvalidError, match="lifetime"):
        decode_service_token(token, SETTINGS)


# ── Settings guard rails ────────────────────────────────────────────────

PROD_APP = AppSettings(env="prod")
PROD_AUTH = AuthSettings(jwt_secret_key=SecretStr("a" * 48))


def test_default_internal_secret_is_rejected_in_prod() -> None:
    internal = InternalSettings(_env_file=None)  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="INTERNAL_SECRET_KEY must be set"):
        Settings(app=PROD_APP, auth=PROD_AUTH, internal=internal)


def test_internal_secret_must_differ_from_jwt_secret_in_prod() -> None:
    internal = InternalSettings(_env_file=None, secret_key=SecretStr("a" * 48))  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="must differ"):
        Settings(app=PROD_APP, auth=PROD_AUTH, internal=internal)
