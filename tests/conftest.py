"""Shared fixtures.

Unit tests (tests/unit) need nothing external. Integration tests
(tests/integration) need Postgres + Redis and run in Docker:
    docker compose -f docker-compose.test.yml run --rm test

Each integration test runs inside one outer transaction that is rolled back
afterwards, so tests never see each other's data. Service-level commits
become SAVEPOINT releases (`join_transaction_mode="create_savepoint"`).
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

import app.db.models  # registers every model on Base.metadata
from app.core.config import get_settings
from app.core.redis import get_redis
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.modules.notifications.dependencies import get_notification_service
from app.modules.notifications.service import EmailJob, NotificationService
from app.modules.users.models import User
from tests.factories.auth import auth_headers
from tests.factories.users import create_user

settings = get_settings()
DATABASE_URL = settings.db.url.render_as_string(hide_password=False)


def _run_on_database(fn: Callable[[Connection], None]) -> None:
    async def _run() -> None:
        engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.run_sync(fn)
        await engine.dispose()

    asyncio.run(_run())


def _recreate_schema(conn: Connection) -> None:
    Base.metadata.drop_all(conn)
    Base.metadata.create_all(conn)


@pytest.fixture(scope="session")
def _database() -> Iterator[None]:
    # Safety net: this fixture drops every table.
    if settings.app.env != "test":
        pytest.skip(
            "Integration tests need APP_ENV=test and a test database. "
            "Run: docker compose -f docker-compose.test.yml run --rm test"
        )
    _run_on_database(_recreate_schema)
    yield
    _run_on_database(Base.metadata.drop_all)


@pytest.fixture
async def db_session(_database: None) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with engine.connect() as conn:
        transaction = await conn.begin()
        session = AsyncSession(
            bind=conn,
            expire_on_commit=False,
            autoflush=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()


@pytest.fixture
async def redis_client(_database: None) -> AsyncIterator[Redis]:
    """A Redis client for this test's event loop; the database is emptied afterwards."""
    client = Redis.from_url(settings.redis.url, decode_responses=True)
    yield client
    await client.flushdb()
    await client.aclose()


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def outbox() -> list[EmailJob]:
    """Emails the API queued during the test (nothing reaches the broker)."""
    return []


@pytest.fixture
async def client(
    app: FastAPI, db_session: AsyncSession, redis_client: Redis, outbox: list[EmailJob]
) -> AsyncIterator[AsyncClient]:
    """HTTP client bound to the test database session and Redis client.
    Queued emails are captured in `outbox`."""

    async def _capture(job: EmailJob) -> None:
        outbox.append(job)

    async def _get_test_db() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _get_test_redis() -> Redis:
        return redis_client

    app.dependency_overrides[get_db] = _get_test_db
    app.dependency_overrides[get_redis] = _get_test_redis
    app.dependency_overrides[get_notification_service] = lambda: NotificationService(_capture)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
async def client_no_db(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """HTTP client for endpoints that never touch the database."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


# ── Users and auth headers ──────────────────────────────────────────────


@pytest.fixture
async def user(db_session: AsyncSession) -> User:
    return await create_user(db_session)


@pytest.fixture
async def superuser(db_session: AsyncSession) -> User:
    return await create_user(db_session, is_superuser=True)


@pytest.fixture
def user_headers(user: User) -> dict[str, str]:
    return auth_headers(user)


@pytest.fixture
def admin_headers(superuser: User) -> dict[str, str]:
    return auth_headers(superuser)
