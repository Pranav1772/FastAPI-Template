from datetime import timedelta

from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User
from tests.factories.auth import make_access_token
from tests.factories.users import DEFAULT_PASSWORD, create_user, user_create_payload

AUTH_URL = "/api/v1/auth"
REGISTER_URL = f"{AUTH_URL}/register"
TOKEN_URL = f"{AUTH_URL}/token"
REFRESH_URL = f"{AUTH_URL}/refresh"
LOGOUT_URL = f"{AUTH_URL}/logout"
ME_URL = "/api/v1/users/me"


async def login(
    client: AsyncClient, email: str, password: str = DEFAULT_PASSWORD, **form: str
) -> Response:
    return await client.post(TOKEN_URL, data={"username": email, "password": password, **form})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ── Register ────────────────────────────────────────────────────────────


async def test_register_new_email_returns_201_regular_user(client: AsyncClient) -> None:
    response = await client.post(REGISTER_URL, json=user_create_payload())

    assert response.status_code == 201
    assert response.json()["is_superuser"] is False


async def test_register_duplicate_email_returns_409(client: AsyncClient, user: User) -> None:
    response = await client.post(REGISTER_URL, json=user_create_payload(email=user.email))

    assert response.status_code == 409


async def test_register_then_login_then_read_me(client: AsyncClient) -> None:
    payload = user_create_payload()
    await client.post(REGISTER_URL, json=payload)

    token = (await login(client, payload["email"], payload["password"])).json()["access_token"]
    response = await client.get(ME_URL, headers=bearer(token))

    assert response.status_code == 200
    assert response.json()["email"] == payload["email"]


# ── Token (login) ───────────────────────────────────────────────────────


async def test_login_valid_credentials_returns_token_pair(client: AsyncClient, user: User) -> None:
    response = await login(client, user.email)

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["scope"] == "me"
    assert body["expires_in"] == 15 * 60
    assert body["access_token"]
    assert body["refresh_token"]


async def test_login_email_is_case_insensitive(client: AsyncClient, user: User) -> None:
    response = await login(client, user.email.upper())

    assert response.status_code == 200


async def test_login_superuser_gets_all_scopes(client: AsyncClient, superuser: User) -> None:
    response = await login(client, superuser.email)

    assert response.json()["scope"] == "me users:read users:write"


async def test_login_superuser_can_request_fewer_scopes(
    client: AsyncClient, superuser: User
) -> None:
    response = await login(client, superuser.email, scope="users:read")

    assert response.json()["scope"] == "users:read"


async def test_login_wrong_password_returns_401(client: AsyncClient, user: User) -> None:
    response = await login(client, user.email, "wrong-password")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_login_unknown_email_returns_same_401(client: AsyncClient) -> None:
    response = await login(client, "nobody@example.com")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_login_inactive_user_returns_401(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    inactive = await create_user(db_session, is_active=False)

    response = await login(client, inactive.email)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "inactive_user"


async def test_login_regular_user_requesting_admin_scope_returns_400(
    client: AsyncClient, user: User
) -> None:
    response = await login(client, user.email, scope="me users:write")

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_scope"
    assert error["details"] == {"invalid_scopes": ["users:write"]}


# ── Access token validation ─────────────────────────────────────────────


async def test_expired_access_token_returns_401_token_expired(
    client: AsyncClient, user: User
) -> None:
    token = make_access_token(user, expires_delta=timedelta(seconds=-1))

    response = await client.get(ME_URL, headers=bearer(token))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_expired"


async def test_garbage_access_token_returns_401_invalid_token(client: AsyncClient) -> None:
    response = await client.get(ME_URL, headers=bearer("not.a.jwt"))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"
    assert 'error="invalid_token"' in response.headers["WWW-Authenticate"]


async def test_token_of_deleted_user_returns_401(
    client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    token = make_access_token(user)
    await db_session.delete(user)
    await db_session.flush()

    response = await client.get(ME_URL, headers=bearer(token))

    assert response.status_code == 401


# ── Refresh rotation ────────────────────────────────────────────────────


async def test_refresh_returns_new_pair_and_keeps_scopes(
    client: AsyncClient, superuser: User
) -> None:
    first = (await login(client, superuser.email, scope="users:read")).json()

    response = await client.post(REFRESH_URL, json={"refresh_token": first["refresh_token"]})

    assert response.status_code == 200
    second = response.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert second["scope"] == "users:read"
    me = await client.get("/api/v1/users", headers=bearer(second["access_token"]))
    assert me.status_code == 200


async def test_refresh_reused_token_revokes_whole_family(client: AsyncClient, user: User) -> None:
    original = (await login(client, user.email)).json()["refresh_token"]
    rotated = (await client.post(REFRESH_URL, json={"refresh_token": original})).json()[
        "refresh_token"
    ]

    reuse = await client.post(REFRESH_URL, json={"refresh_token": original})
    after_reuse = await client.post(REFRESH_URL, json={"refresh_token": rotated})

    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "refresh_token_reused"
    assert after_reuse.status_code == 401


async def test_refresh_unknown_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(REFRESH_URL, json={"refresh_token": "does-not-exist"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_refresh_token"


async def test_refresh_after_user_demoted_drops_admin_scopes(
    client: AsyncClient, db_session: AsyncSession, superuser: User
) -> None:
    refresh_token = (await login(client, superuser.email)).json()["refresh_token"]
    superuser.is_superuser = False
    await db_session.flush()

    response = await client.post(REFRESH_URL, json={"refresh_token": refresh_token})

    assert response.json()["scope"] == "me"


# ── Logout ──────────────────────────────────────────────────────────────


async def test_logout_revokes_access_and_refresh_tokens(client: AsyncClient, user: User) -> None:
    tokens = (await login(client, user.email)).json()

    response = await client.post(
        LOGOUT_URL,
        json={"refresh_token": tokens["refresh_token"]},
        headers=bearer(tokens["access_token"]),
    )
    me = await client.get(ME_URL, headers=bearer(tokens["access_token"]))
    refresh = await client.post(REFRESH_URL, json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 204
    assert me.status_code == 401
    assert me.json()["error"]["code"] == "token_revoked"
    assert refresh.status_code == 401


async def test_logout_without_body_revokes_access_token_only(
    client: AsyncClient, user: User
) -> None:
    tokens = (await login(client, user.email)).json()

    response = await client.post(LOGOUT_URL, headers=bearer(tokens["access_token"]))
    refresh = await client.post(REFRESH_URL, json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 204
    assert refresh.status_code == 200


async def test_logout_without_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(LOGOUT_URL)

    assert response.status_code == 401
