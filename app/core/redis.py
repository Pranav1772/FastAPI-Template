"""Shared async Redis client (one connection pool per process)."""

from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis

from app.core.config import get_settings

_client: Redis | None = None


def get_redis_client() -> Redis:
    global _client
    if _client is None:
        _client = Redis.from_url(
            get_settings().redis.url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=5,
        )
    return _client


async def get_redis() -> Redis:
    return get_redis_client()


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


RedisDep = Annotated[Redis, Depends(get_redis)]
