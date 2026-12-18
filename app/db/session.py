"""Async engine, session factory and the `get_db` dependency."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings

_db_settings = get_settings().db

engine = create_async_engine(
    _db_settings.url,
    echo=_db_settings.echo,
    pool_size=_db_settings.pool_size,
    max_overflow=_db_settings.max_overflow,
    pool_pre_ping=True,
)

SessionLocal = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """One session per request. Services commit explicitly; anything left
    uncommitted is rolled back when the session closes."""
    async with SessionLocal() as session:
        yield session


@asynccontextmanager
async def task_session() -> AsyncIterator[AsyncSession]:
    """A session for code that runs outside the API's event loop (Celery tasks).

    Each task runs in its own `asyncio.run()` loop, and asyncpg connections
    cannot move between loops, so this uses a throwaway NullPool engine
    instead of the shared pool above.
    """
    task_engine = create_async_engine(_db_settings.url, echo=_db_settings.echo, poolclass=NullPool)
    try:
        async with AsyncSession(task_engine, expire_on_commit=False, autoflush=False) as session:
            yield session
    finally:
        await task_engine.dispose()
