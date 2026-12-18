from typing import Literal

from pydantic import BaseModel, Field

RawToken = Field(min_length=1, max_length=512)


class TokenResponse(BaseModel):
    """OAuth2 token response (RFC 6749 §5.1) plus refresh-token lifetime."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Access token lifetime in seconds.")
    refresh_token: str
    refresh_token_expires_in: int = Field(description="Refresh token lifetime in seconds.")
    scope: str = Field(description="Space-separated granted scopes.")


class RefreshTokenRequest(BaseModel):
    refresh_token: str = RawToken


class LogoutRequest(BaseModel):
    refresh_token: str | None = Field(
        default=None,
        max_length=512,
        description="If given, this token and every token rotated from the same login are revoked.",
    )
