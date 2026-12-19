import pytest
from redis.asyncio import Redis

from app.core.ai.errors import AIRateLimitError
from app.core.ai.rate_limit import AIRateLimiter


async def test_rate_limiter_counts_per_key_and_window(redis_client: Redis) -> None:
    now = [120.0]
    limiter = AIRateLimiter(redis_client, limit_per_minute=1, clock=lambda: now[0])

    await limiter.check("a")
    await limiter.check("b")
    with pytest.raises(AIRateLimitError) as info:
        await limiter.check("a")
    assert info.value.headers == {"Retry-After": "60"}

    now[0] = 180.0  # next minute
    await limiter.check("a")


async def test_rate_limit_zero_means_unlimited(redis_client: Redis) -> None:
    limiter = AIRateLimiter(redis_client, limit_per_minute=0)
    for _ in range(5):
        await limiter.check("a")
    assert await redis_client.keys("ai:rate:*") == []
