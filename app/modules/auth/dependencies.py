"""Auth dependencies for every protected route.

CurrentUser                          → any valid token with the `me` scope
Security(get_current_user, scopes=[Scope.USERS_READ])
                                     → token must carry `users:read`
"""

import uuid
from typing import Annotated

from fastapi import Depends, Security
from fastapi.security import SecurityScopes

from app.api.deps import DbSession, SettingsDep
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.oauth2 import Scope, oauth2_scheme
from app.core.redis import RedisDep
from app.core.security import (
    AccessTokenClaims,
    TokenExpiredError,
    TokenInvalidError,
    decode_access_token,
)
from app.modules.auth.denylist import TokenDenylist
from app.modules.auth.service import AuthService
from app.modules.users.models import User
from app.modules.users.repository import UserRepository


def get_token_denylist(redis: RedisDep) -> TokenDenylist:
    return TokenDenylist(redis)


TokenDenylistDep = Annotated[TokenDenylist, Depends(get_token_denylist)]


def get_auth_service(
    db: DbSession, settings: SettingsDep, denylist: TokenDenylistDep
) -> AuthService:
    return AuthService(db, settings.auth, denylist)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


async def get_token_claims(
    security_scopes: SecurityScopes,
    token: Annotated[str, Depends(oauth2_scheme)],
    settings: SettingsDep,
    denylist: TokenDenylistDep,
) -> AccessTokenClaims:
    """Validates the bearer token and checks it carries every required scope."""
    challenge = (
        f'Bearer scope="{security_scopes.scope_str}"' if security_scopes.scopes else "Bearer"
    )
    try:
        claims = decode_access_token(token, settings.auth)
    except TokenExpiredError as exc:
        raise UnauthorizedError(
            "Access token has expired.",
            code="token_expired",
            headers={"WWW-Authenticate": f'{challenge}, error="invalid_token"'},
        ) from exc
    except TokenInvalidError as exc:
        raise UnauthorizedError(
            "Access token is invalid.",
            code="invalid_token",
            headers={"WWW-Authenticate": f'{challenge}, error="invalid_token"'},
        ) from exc

    if await denylist.contains(claims.jti):
        raise UnauthorizedError(
            "Access token has been revoked.",
            code="token_revoked",
            headers={"WWW-Authenticate": f'{challenge}, error="invalid_token"'},
        )

    missing = [scope for scope in security_scopes.scopes if scope not in claims.scopes]
    if missing:
        raise ForbiddenError(
            "Not enough permissions.",
            code="insufficient_scope",
            details={"required_scopes": missing},
            headers={"WWW-Authenticate": f'{challenge}, error="insufficient_scope"'},
        )
    return claims


async def get_current_user(
    claims: Annotated[AccessTokenClaims, Security(get_token_claims)],
    db: DbSession,
) -> User:
    """Loads the token's user on every request, so deactivating or deleting a
    user takes effect immediately rather than when their token expires."""
    user = await UserRepository(db).get_by_id(uuid.UUID(claims.subject))
    if user is None or not user.is_active:
        raise UnauthorizedError(
            "This account is disabled or no longer exists.",
            code="inactive_user",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Security(get_current_user, scopes=[Scope.ME])]
CurrentClaims = Annotated[AccessTokenClaims, Security(get_token_claims)]
