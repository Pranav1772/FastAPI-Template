import asyncio
from collections.abc import Coroutine
from typing import Any


def run_async[T](coro: Coroutine[Any, Any, T]) -> T:
    """Run async code from a (sync) Celery task in a fresh event loop.

    Use `app.db.session.task_session()` for database access inside it: the
    API's pooled engine is bound to a different loop.
    """
    return asyncio.run(coro)
