import logging
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.deps import SettingsDep
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.internal_auth import ServiceClaims, decode_service_token
from app.core.security import TokenExpiredError, TokenInvalidError

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)
_CHALLENGE = {"WWW-Authenticate": 'Bearer realm="internal"'}


async def get_service_caller(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: SettingsDep,
) -> ServiceClaims:
    if credentials is None:
        raise UnauthorizedError(
            "A service token is required.", code="service_token_missing", headers=_CHALLENGE
        )
    try:
        claims = decode_service_token(credentials.credentials, settings.internal)
    except TokenExpiredError as exc:
        raise UnauthorizedError(
            "Service token has expired.", code="service_token_expired", headers=_CHALLENGE
        ) from exc
    except TokenInvalidError as exc:
        raise UnauthorizedError(
            "Service token is invalid.", code="invalid_service_token", headers=_CHALLENGE
        ) from exc

    if claims.service not in settings.internal.allowed_callers:
        logger.warning("Internal call from unknown service", extra={"caller": claims.service})
        raise ForbiddenError(
            "This service may not call the internal API.", code="service_not_allowed"
        )
    return claims


ServiceCaller = Annotated[ServiceClaims, Depends(get_service_caller)]
