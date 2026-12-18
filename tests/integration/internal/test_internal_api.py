from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User
from tests.factories.internal import service_headers
from tests.factories.users import DEFAULT_PASSWORD

PING_URL = "/internal/ping"
STATS_URL = "/internal/stats"


# ── Authentication ──────────────────────────────────────────────────────


async def test_missing_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(PING_URL)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "service_token_missing"
    assert response.headers["WWW-Authenticate"] == 'Bearer realm="internal"'


async def test_user_access_token_returns_401(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.get(PING_URL, headers=admin_headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_service_token"


async def test_expired_token_returns_401(client: AsyncClient) -> None:
    old = datetime.now(UTC) - timedelta(minutes=10)

    response = await client.get(PING_URL, headers=service_headers(now=old))

    assert response.json()["error"]["code"] == "service_token_expired"


async def test_unknown_service_returns_403(client: AsyncClient) -> None:
    response = await client.get(PING_URL, headers=service_headers("intruder"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "service_not_allowed"


async def test_ping_echoes_the_caller(client: AsyncClient) -> None:
    response = await client.get(PING_URL, headers=service_headers("scheduler"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "caller": "scheduler"}


async def test_every_internal_route_requires_a_token(client: AsyncClient, user: User) -> None:
    for url in (PING_URL, STATS_URL, f"/internal/users/{user.id}"):
        assert (await client.get(url)).status_code == 401, url


async def test_internal_routes_are_hidden_from_openapi(client: AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]

    assert not [path for path in paths if path.startswith("/internal")]


# ── Endpoints ───────────────────────────────────────────────────────────


async def test_stats_counts_users_and_sessions(
    client: AsyncClient, db_session: AsyncSession, user: User, superuser: User
) -> None:
    superuser.is_active = False
    await db_session.flush()
    login = await client.post(
        "/api/v1/auth/token", data={"username": user.email, "password": DEFAULT_PASSWORD}
    )
    assert login.status_code == 200

    response = await client.get(STATS_URL, headers=service_headers())

    assert response.status_code == 200
    assert response.json() == {"users_total": 2, "users_active": 1, "refresh_tokens_active": 1}


async def test_get_user(client: AsyncClient, user: User) -> None:
    response = await client.get(f"/internal/users/{user.id}", headers=service_headers())

    assert response.status_code == 200
    assert response.json()["email"] == user.email


async def test_get_unknown_user_returns_404(client: AsyncClient) -> None:
    response = await client.get(
        "/internal/users/00000000-0000-0000-0000-000000000000", headers=service_headers()
    )

    assert response.status_code == 404
