from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.security import OAuth2PasswordRequestForm

from app.modules.auth.dependencies import AuthServiceDep, CurrentClaims
from app.modules.auth.schemas import LogoutRequest, RefreshTokenRequest, TokenResponse
from app.modules.users.dependencies import UserServiceDep
from app.modules.users.schemas import UserCreate, UserRead

router = APIRouter(prefix="/auth", tags=["auth"])

_UNAUTHORIZED: dict[int | str, dict[str, Any]] = {
    status.HTTP_401_UNAUTHORIZED: {"description": "Invalid or expired credentials"}
}


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    summary="Sign up (creates a regular user, sends a welcome email)",
)
async def register(payload: UserCreate, users: UserServiceDep) -> UserRead:
    return UserRead.model_validate(await users.register(payload))


@router.post(
    "/token",
    summary="Log in (OAuth2 password grant)",
    responses={**_UNAUTHORIZED, status.HTTP_400_BAD_REQUEST: {"description": "Invalid scope"}},
)
async def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    auth: AuthServiceDep,
    request: Request,
) -> TokenResponse:
    """Form fields: `username` (your email), `password`, optional `scope`
    (space-separated). Use the **Authorize** button in /docs to try it."""
    return await auth.login(
        form.username, form.password, form.scopes, request.headers.get("user-agent")
    )


@router.post("/refresh", summary="Rotate a refresh token", responses=_UNAUTHORIZED)
async def refresh(
    payload: RefreshTokenRequest, auth: AuthServiceDep, request: Request
) -> TokenResponse:
    """Returns a new access + refresh token pair. The refresh token sent is
    revoked; sending it again revokes every token from that login."""
    return await auth.refresh(payload.refresh_token, request.headers.get("user-agent"))


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Log out",
    responses=_UNAUTHORIZED,
)
async def logout(
    claims: CurrentClaims, auth: AuthServiceDep, payload: LogoutRequest | None = None
) -> None:
    """Revokes the current access token and, if given, the refresh token."""
    await auth.logout(claims, payload.refresh_token if payload else None)
