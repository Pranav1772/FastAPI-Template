"""Service-to-service tokens for the internal API.

A caller (e.g. the worker) mints a JWT per request:
    sub  = its service name     aud = "internal-api"
    type = "service"            exp = now + INTERNAL_TOKEN_TTL_SECONDS (default 60 s)
signed with INTERNAL_SECRET_KEY. The short lifetime limits replay; the
separate key means user access tokens are never accepted here (and vice versa).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import InternalSettings
from app.core.security import TokenExpiredError, TokenInvalidError

SERVICE_TOKEN_TYPE = "service"
SERVICE_TOKEN_AUDIENCE = "internal-api"
SERVICE_TOKEN_ISSUER = "fastapi-template-internal"
_ALGORITHM = "HS256"
_CLOCK_SKEW = timedelta(seconds=10)


@dataclass(frozen=True, slots=True)
class ServiceClaims:
    service: str
    issued_at: datetime
    expires_at: datetime


def create_service_token(
    service: str, settings: InternalSettings, *, now: datetime | None = None
) -> str:
    issued_at = (now or datetime.now(UTC)).replace(microsecond=0)
    payload = {
        "sub": service,
        "type": SERVICE_TOKEN_TYPE,
        "iss": SERVICE_TOKEN_ISSUER,
        "aud": SERVICE_TOKEN_AUDIENCE,
        "iat": issued_at,
        "exp": issued_at + timedelta(seconds=settings.token_ttl_seconds),
    }
    return jwt.encode(payload, settings.secret_key.get_secret_value(), algorithm=_ALGORITHM)


def decode_service_token(token: str, settings: InternalSettings) -> ServiceClaims:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            algorithms=[_ALGORITHM],
            audience=SERVICE_TOKEN_AUDIENCE,
            issuer=SERVICE_TOKEN_ISSUER,
            leeway=_CLOCK_SKEW,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError("Service token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenInvalidError("Service token is invalid") from exc

    if payload.get("type") != SERVICE_TOKEN_TYPE:
        raise TokenInvalidError("Not a service token")
    issued_at = datetime.fromtimestamp(payload["iat"], tz=UTC)
    expires_at = datetime.fromtimestamp(payload["exp"], tz=UTC)
    # Refuse long-lived tokens even if correctly signed.
    if expires_at - issued_at > timedelta(seconds=settings.token_ttl_seconds):
        raise TokenInvalidError("Service token lifetime is too long")
    return ServiceClaims(service=str(payload["sub"]), issued_at=issued_at, expires_at=expires_at)
