"""Login, refresh-token rotation and logout."""

import logging
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AuthSettings
from app.core.exceptions import UnauthorizedError
from app.core.oauth2 import allowed_scopes, resolve_requested_scopes
from app.core.security import (
    AccessTokenClaims,
    create_access_token,
    generate_refresh_token,
    hash_token,
    verify_password,
    verify_password_dummy,
)
from app.modules.auth.denylist import TokenDenylist
from app.modules.auth.models import RefreshToken
from app.modules.auth.repository import RefreshTokenRepository
from app.modules.auth.schemas import TokenResponse
from app.modules.users.models import User
from app.modules.users.repository import UserRepository

logger = logging.getLogger(__name__)

INVALID_CREDENTIALS = "Incorrect email or password."
ACCOUNT_DISABLED = "This account is disabled."


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        settings: AuthSettings,
        denylist: TokenDenylist,
        *,
        users: UserRepository | None = None,
        refresh_tokens: RefreshTokenRepository | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.denylist = denylist
        self.users = users or UserRepository(session)
        self.refresh_tokens = refresh_tokens or RefreshTokenRepository(session)

    async def authenticate(self, email: str, password: str) -> User:
        user = await self.users.get_by_email(email)
        if user is None:
            verify_password_dummy(password)
            raise UnauthorizedError(INVALID_CREDENTIALS, code="invalid_credentials")
        if not verify_password(password, user.hashed_password):
            raise UnauthorizedError(INVALID_CREDENTIALS, code="invalid_credentials")
        if not user.is_active:
            raise UnauthorizedError(ACCOUNT_DISABLED, code="inactive_user")
        return user

    async def login(
        self,
        email: str,
        password: str,
        requested_scopes: Iterable[str] = (),
        user_agent: str | None = None,
    ) -> TokenResponse:
        try:
            user = await self.authenticate(email, password)
        except UnauthorizedError:
            logger.warning("Failed login attempt")
            raise

        scopes = resolve_requested_scopes(
            requested_scopes, allowed_scopes(is_superuser=user.is_superuser)
        )
        response, _ = await self._issue_tokens(
            user, scopes, family_id=uuid.uuid4(), user_agent=user_agent
        )
        await self.session.commit()
        logger.info("User logged in", extra={"user_id": str(user.id)})
        return response

    async def refresh(self, raw_refresh_token: str, user_agent: str | None = None) -> TokenResponse:
        now = datetime.now(UTC)
        stored = await self.refresh_tokens.get_by_hash(
            hash_token(raw_refresh_token), for_update=True
        )
        if stored is None:
            raise UnauthorizedError("Invalid refresh token.", code="invalid_refresh_token")

        if stored.revoked_at is not None:
            # A rotated-out token came back: it was probably stolen. Kill the
            # whole login so neither the thief nor the victim can keep using it.
            await self.refresh_tokens.revoke_family(stored.family_id, now=now)
            await self.session.commit()
            logger.warning(
                "Refresh token reuse detected; token family revoked",
                extra={"user_id": str(stored.user_id), "family_id": str(stored.family_id)},
            )
            raise UnauthorizedError(
                "Refresh token has already been used.", code="refresh_token_reused"
            )

        if stored.expires_at <= now:
            raise UnauthorizedError("Refresh token has expired.", code="refresh_token_expired")

        user = await self.users.get_by_id(stored.user_id)
        if user is None or not user.is_active:
            await self.refresh_tokens.revoke_family(stored.family_id, now=now)
            await self.session.commit()
            raise UnauthorizedError(ACCOUNT_DISABLED, code="inactive_user")

        # Keep the originally granted scopes, minus any the user has since lost.
        still_allowed = allowed_scopes(is_superuser=user.is_superuser)
        scopes = sorted(s for s in stored.scopes.split() if s in still_allowed)

        stored.revoked_at = now
        response, replacement = await self._issue_tokens(
            user, scopes, family_id=stored.family_id, user_agent=user_agent, now=now
        )
        stored.replaced_by_id = replacement.id
        await self.session.commit()
        return response

    async def logout(self, claims: AccessTokenClaims, raw_refresh_token: str | None) -> None:
        if raw_refresh_token:
            stored = await self.refresh_tokens.get_by_hash(hash_token(raw_refresh_token))
            if stored is not None and str(stored.user_id) == claims.subject:
                await self.refresh_tokens.revoke_family(stored.family_id, now=datetime.now(UTC))
                await self.session.commit()
        await self.denylist.add(claims.jti, claims.expires_at)
        logger.info("User logged out", extra={"user_id": claims.subject})

    async def _issue_tokens(
        self,
        user: User,
        scopes: list[str],
        *,
        family_id: uuid.UUID,
        user_agent: str | None,
        now: datetime | None = None,
    ) -> tuple[TokenResponse, RefreshToken]:
        now = now or datetime.now(UTC)
        access_token, _ = create_access_token(str(user.id), scopes, self.settings, now=now)

        raw_refresh_token = generate_refresh_token()
        refresh_ttl = timedelta(days=self.settings.refresh_token_expire_days)
        stored = await self.refresh_tokens.add(
            RefreshToken(
                user_id=user.id,
                token_hash=hash_token(raw_refresh_token),
                family_id=family_id,
                scopes=" ".join(scopes),
                expires_at=now + refresh_ttl,
                user_agent=user_agent[:255] if user_agent else None,
            )
        )
        response = TokenResponse(
            access_token=access_token,
            expires_in=self.settings.access_token_expire_minutes * 60,
            refresh_token=raw_refresh_token,
            refresh_token_expires_in=int(refresh_ttl.total_seconds()),
            scope=" ".join(scopes),
        )
        return response, stored
