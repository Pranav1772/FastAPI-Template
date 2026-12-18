"""Security primitives: password hashing, JWT access tokens, opaque refresh tokens.

Access tokens are short-lived signed JWTs (stateless, checked on every request).
Refresh tokens are random strings; only their SHA-256 hash is stored, so a
database leak does not expose usable tokens.
"""

import hashlib
import secrets
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from pwdlib import PasswordHash

from app.core.config import AuthSettings

# ── Passwords ───────────────────────────────────────────────────────────

# Argon2id with the library's recommended parameters.
_password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return _password_hash.verify(password, hashed_password)


@lru_cache
def _dummy_hash() -> str:
    return _password_hash.hash(secrets.token_urlsafe(16))


def verify_password_dummy(password: str) -> None:
    """Spend the same time as a real check when the user does not exist, so
    response timing does not reveal which emails are registered."""
    _password_hash.verify(password, _dummy_hash())


# ── Access tokens (JWT) ─────────────────────────────────────────────────

ACCESS_TOKEN_TYPE = "access"


class TokenError(Exception):
    """Base class for access-token validation failures."""


class TokenExpiredError(TokenError):
    pass


class TokenInvalidError(TokenError):
    pass


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    subject: str  # user id
    jti: str  # unique token id, used for revocation
    scopes: frozenset[str]
    issued_at: datetime
    expires_at: datetime


def create_access_token(
    subject: str,
    scopes: Iterable[str],
    settings: AuthSettings,
    *,
    now: datetime | None = None,
    expires_delta: timedelta | None = None,
) -> tuple[str, AccessTokenClaims]:
    issued_at = (now or datetime.now(UTC)).replace(microsecond=0)
    expires_at = issued_at + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    claims = AccessTokenClaims(
        subject=subject,
        jti=uuid.uuid4().hex,
        scopes=frozenset(scopes),
        issued_at=issued_at,
        expires_at=expires_at,
    )
    payload = {
        "sub": subject,
        "jti": claims.jti,
        "type": ACCESS_TOKEN_TYPE,
        "scope": " ".join(sorted(claims.scopes)),  # RFC 9068 style
        "iat": issued_at,
        "exp": expires_at,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    token = jwt.encode(
        payload, settings.jwt_secret_key.get_secret_value(), algorithm=settings.jwt_algorithm
    )
    return token, claims


def decode_access_token(token: str, settings: AuthSettings) -> AccessTokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "jti", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError("Access token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenInvalidError("Access token is invalid") from exc

    if payload.get("type") != ACCESS_TOKEN_TYPE:
        raise TokenInvalidError("Not an access token")

    return AccessTokenClaims(
        subject=str(payload["sub"]),
        jti=str(payload["jti"]),
        scopes=frozenset(str(payload.get("scope", "")).split()),
        issued_at=datetime.fromtimestamp(payload["iat"], tz=UTC),
        expires_at=datetime.fromtimestamp(payload["exp"], tz=UTC),
    )


# ── Refresh tokens (opaque) ─────────────────────────────────────────────


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
