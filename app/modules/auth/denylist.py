"""Revoked access tokens, kept in Redis until they would have expired anyway."""

from datetime import UTC, datetime

from redis.asyncio import Redis


class TokenDenylist:
    KEY_PREFIX = "auth:denylist:"

    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def add(self, jti: str, expires_at: datetime) -> None:
        ttl_seconds = int((expires_at - datetime.now(UTC)).total_seconds()) + 1
        if ttl_seconds > 0:
            await self.redis.set(f"{self.KEY_PREFIX}{jti}", "1", ex=ttl_seconds)

    async def contains(self, jti: str) -> bool:
        return bool(await self.redis.exists(f"{self.KEY_PREFIX}{jti}"))
