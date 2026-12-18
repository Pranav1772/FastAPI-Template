"""OAuth2 scheme and scopes.

Scopes are the unit of permission. A user's role decides which scopes they
may hold; a client may ask for fewer via the `scope` field of the token form.
Routes declare what they need with `Security(get_current_user, scopes=[...])`.
"""

from collections.abc import Iterable
from enum import StrEnum

from fastapi.security import OAuth2PasswordBearer

from app.core.config import get_settings
from app.core.exceptions import BadRequestError


class Scope(StrEnum):
    ME = "me"
    USERS_READ = "users:read"
    USERS_WRITE = "users:write"


SCOPE_DESCRIPTIONS: dict[str, str] = {
    Scope.ME: "Read and update your own profile.",
    Scope.USERS_READ: "Read any user.",
    Scope.USERS_WRITE: "Create, update and delete any user.",
}

# Role → scopes the role may be granted.
USER_SCOPES: frozenset[str] = frozenset({Scope.ME})
SUPERUSER_SCOPES: frozenset[str] = frozenset(Scope)


def allowed_scopes(*, is_superuser: bool) -> frozenset[str]:
    return SUPERUSER_SCOPES if is_superuser else USER_SCOPES


def resolve_requested_scopes(requested: Iterable[str], allowed: frozenset[str]) -> list[str]:
    """No scopes requested → grant everything allowed. Otherwise grant exactly
    what was requested, or fail with `invalid_scope` (RFC 6749 §5.2)."""
    requested_set = set(requested)
    if not requested_set:
        return sorted(allowed)
    invalid = requested_set - allowed
    if invalid:
        raise BadRequestError(
            "One or more requested scopes are not allowed.",
            code="invalid_scope",
            details={"invalid_scopes": sorted(invalid)},
        )
    return sorted(requested_set)


oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{get_settings().app.api_v1_prefix}/auth/token",
    scopes=SCOPE_DESCRIPTIONS,
)
