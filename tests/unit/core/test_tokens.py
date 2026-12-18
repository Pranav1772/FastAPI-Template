from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import AuthSettings
from app.core.security import (
    TokenExpiredError,
    TokenInvalidError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_token,
)

SETTINGS = AuthSettings(jwt_secret_key="unit-test-secret-key-0123456789abcdef")  # type: ignore[arg-type]


def test_access_token_roundtrip_preserves_claims() -> None:
    token, issued = create_access_token("user-123", ["me", "users:read"], SETTINGS)

    decoded = decode_access_token(token, SETTINGS)

    assert decoded == issued
    assert decoded.scopes == frozenset({"me", "users:read"})


def test_access_token_scope_claim_is_space_separated_and_sorted() -> None:
    token, _ = create_access_token("user-123", ["users:read", "me"], SETTINGS)

    payload = jwt.decode(token, options={"verify_signature": False})

    assert payload["scope"] == "me users:read"
    assert payload["type"] == "access"


def test_decode_expired_token_raises_token_expired() -> None:
    token, _ = create_access_token("u", [], SETTINGS, expires_delta=timedelta(seconds=-1))

    with pytest.raises(TokenExpiredError):
        decode_access_token(token, SETTINGS)


def test_decode_token_signed_with_other_secret_raises_invalid() -> None:
    other = AuthSettings(jwt_secret_key="a-completely-different-secret-key-0123456")  # type: ignore[arg-type]
    token, _ = create_access_token("u", [], other)

    with pytest.raises(TokenInvalidError):
        decode_access_token(token, SETTINGS)


def test_decode_token_for_other_audience_raises_invalid() -> None:
    other = SETTINGS.model_copy(update={"jwt_audience": "another-api"})
    token, _ = create_access_token("u", [], other)

    with pytest.raises(TokenInvalidError):
        decode_access_token(token, SETTINGS)


def test_decode_token_with_wrong_type_raises_invalid() -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "u",
            "jti": "x",
            "type": "refresh",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": SETTINGS.jwt_issuer,
            "aud": SETTINGS.jwt_audience,
        },
        SETTINGS.jwt_secret_key.get_secret_value(),
        algorithm="HS256",
    )

    with pytest.raises(TokenInvalidError):
        decode_access_token(token, SETTINGS)


def test_decode_unsigned_token_raises_invalid() -> None:
    token = jwt.encode({"sub": "u"}, key=None, algorithm="none")

    with pytest.raises(TokenInvalidError):
        decode_access_token(token, SETTINGS)


def test_refresh_tokens_are_unique_and_hash_is_stable() -> None:
    first, second = generate_refresh_token(), generate_refresh_token()

    assert first != second
    assert hash_token(first) == hash_token(first)
    assert hash_token(first) != first
    assert len(hash_token(first)) == 64
