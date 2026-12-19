"""Request limit per key (e.g. a user id), so one caller cannot run up the bill.

Not used by default: the template has no AI endpoints. Use it in any route
you add that lets clients trigger a model:

    await AIRateLimiter(redis, limit_per_minute=20).check(str(user.id))

Fixed one-minute windows counted in Redis; a limit of 0 turns it off. Over the
limit raises AIRateLimitError: 429 with Retry-After.
"""

import time
from collections.abc import Callable

from redis.asyncio import Redis

from app.core.ai.errors import AIRateLimitError

WINDOW_SECONDS = 60


class AIRateLimiter:
    def __init__(
        self, redis: Redis, limit_per_minute: int, clock: Callable[[], float] = time.time
    ) -> None:
        self.redis = redis
        self.limit = limit_per_minute
        self._clock = clock

    async def check(self, key: str) -> None:
        if self.limit <= 0:
            return
        now = self._clock()
        window = int(now // WINDOW_SECONDS)
        redis_key = f"ai:rate:{key}:{window}"
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.incr(redis_key)
            pipe.expire(redis_key, WINDOW_SECONDS * 2)
            count, _ = await pipe.execute()
        if count > self.limit:
            raise AIRateLimitError(retry_after_seconds=WINDOW_SECONDS - int(now % WINDOW_SECONDS))
