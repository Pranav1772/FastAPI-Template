import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.oauth2 import Scope
from app.core.security import verify_password
from app.modules.users.models import User
from tests.factories.auth import auth_headers
from tests.factories.users import DEFAULT_PASSWORD, create_user, user_create_payload

USERS_URL = "/api/v1/users"
ME_URL = f"{USERS_URL}/me"
TOKEN_URL = "/api/v1/auth/token"
REFRESH_URL = "/api/v1/auth/refresh"


# ── Access control ──────────────────────────────────────────────────────


async def test_list_users_without_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(USERS_URL)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_list_users_regular_user_returns_403_insufficient_scope(
    client: AsyncClient, user_headers: dict[str, str]
) -> None:
    response = await client.get(USERS_URL, headers=user_headers)

    assert response.status_code == 403
    error = response.json()["error"]
    assert error["code"] == "insufficient_scope"
    assert error["details"] == {"required_scopes": ["users:read"]}
    assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]


async def test_write_endpoint_with_read_only_admin_token_returns_403(
    client: AsyncClient, superuser: User
) -> None:
    headers = auth_headers(superuser, scopes=[Scope.USERS_READ])

    response = await client.post(USERS_URL, json=user_create_payload(), headers=headers)

    assert response.status_code == 403


# ── /users/me ───────────────────────────────────────────────────────────


async def test_read_me_returns_own_profile(
    client: AsyncClient, user: User, user_headers: dict[str, str]
) -> None:
    response = await client.get(ME_URL, headers=user_headers)

    assert response.status_code == 200
    assert response.json()["id"] == str(user.id)


async def test_update_me_full_name_returns_200(
    client: AsyncClient, user_headers: dict[str, str]
) -> None:
    response = await client.patch(ME_URL, json={"full_name": "New Name"}, headers=user_headers)

    assert response.status_code == 200
    assert response.json()["full_name"] == "New Name"


async def test_update_me_cannot_grant_self_superuser(
    client: AsyncClient, user_headers: dict[str, str]
) -> None:
    response = await client.patch(ME_URL, json={"is_superuser": True}, headers=user_headers)

    assert response.status_code == 200
    assert response.json()["is_superuser"] is False


async def test_update_me_password_without_current_password_returns_400(
    client: AsyncClient, user_headers: dict[str, str]
) -> None:
    response = await client.patch(
        ME_URL, json={"password": "brand-new-password"}, headers=user_headers
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_current_password"


async def test_update_me_password_revokes_existing_refresh_tokens(
    client: AsyncClient, db_session: AsyncSession, user: User, user_headers: dict[str, str]
) -> None:
    login = await client.post(
        TOKEN_URL, data={"username": user.email, "password": DEFAULT_PASSWORD}
    )
    old_refresh_token = login.json()["refresh_token"]

    response = await client.patch(
        ME_URL,
        json={"password": "brand-new-password", "current_password": DEFAULT_PASSWORD},
        headers=user_headers,
    )
    refresh = await client.post(REFRESH_URL, json={"refresh_token": old_refresh_token})

    assert response.status_code == 200
    await db_session.refresh(user)
    assert verify_password("brand-new-password", user.hashed_password)
    assert refresh.status_code == 401


# ── Admin: create ───────────────────────────────────────────────────────


async def test_create_user_valid_payload_returns_201(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.post(
        USERS_URL, json=user_create_payload(email="New.User@Example.com"), headers=admin_headers
    )

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new.user@example.com"
    assert body["is_active"] is True
    assert uuid.UUID(body["id"])
    assert "password" not in body
    assert "hashed_password" not in body


async def test_create_user_duplicate_email_returns_409(
    client: AsyncClient, user: User, admin_headers: dict[str, str]
) -> None:
    response = await client.post(
        USERS_URL, json=user_create_payload(email=user.email), headers=admin_headers
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "user_email_taken"


async def test_create_user_invalid_email_returns_422_error_envelope(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.post(
        USERS_URL, json=user_create_payload(email="not-an-email"), headers=admin_headers
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["loc"] == ["body", "email"]


async def test_create_user_short_password_returns_422(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.post(
        USERS_URL, json=user_create_payload(password="short"), headers=admin_headers
    )

    assert response.status_code == 422


# ── Admin: read ─────────────────────────────────────────────────────────


async def test_get_user_existing_id_returns_200(
    client: AsyncClient, user: User, admin_headers: dict[str, str]
) -> None:
    response = await client.get(f"{USERS_URL}/{user.id}", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["email"] == user.email


async def test_get_user_unknown_id_returns_404(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.get(f"{USERS_URL}/{uuid.uuid4()}", headers=admin_headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "user_not_found"


async def test_get_user_malformed_id_returns_422(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.get(f"{USERS_URL}/not-a-uuid", headers=admin_headers)

    assert response.status_code == 422


async def test_list_users_paginates(
    client: AsyncClient, db_session: AsyncSession, admin_headers: dict[str, str]
) -> None:
    for _ in range(2):
        await create_user(db_session)  # + the superuser = 3 users

    first = (await client.get(USERS_URL, params={"limit": 2}, headers=admin_headers)).json()
    second = (
        await client.get(USERS_URL, params={"limit": 2, "offset": 2}, headers=admin_headers)
    ).json()

    assert first["total"] == 3
    assert len(first["items"]) == 2
    assert len(second["items"]) == 1
    all_ids = {u["id"] for u in first["items"]} | {u["id"] for u in second["items"]}
    assert len(all_ids) == 3


async def test_list_users_limit_above_max_returns_422(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.get(USERS_URL, params={"limit": 1000}, headers=admin_headers)

    assert response.status_code == 422


# ── Admin: update ───────────────────────────────────────────────────────


async def test_update_user_partial_changes_only_given_fields(
    client: AsyncClient, user: User, admin_headers: dict[str, str]
) -> None:
    response = await client.patch(
        f"{USERS_URL}/{user.id}", json={"full_name": "After"}, headers=admin_headers
    )

    assert response.status_code == 200
    body = response.json()
    assert body["full_name"] == "After"
    assert body["email"] == user.email


async def test_update_user_password_stores_new_hash(
    client: AsyncClient, db_session: AsyncSession, user: User, admin_headers: dict[str, str]
) -> None:
    response = await client.patch(
        f"{USERS_URL}/{user.id}", json={"password": "brand-new-password"}, headers=admin_headers
    )

    assert response.status_code == 200
    await db_session.refresh(user)
    assert verify_password("brand-new-password", user.hashed_password)


async def test_update_user_email_taken_returns_409(
    client: AsyncClient, db_session: AsyncSession, user: User, admin_headers: dict[str, str]
) -> None:
    other = await create_user(db_session)

    response = await client.patch(
        f"{USERS_URL}/{user.id}", json={"email": other.email}, headers=admin_headers
    )

    assert response.status_code == 409


async def test_deactivated_user_token_stops_working_immediately(
    client: AsyncClient, user: User, user_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    await client.patch(f"{USERS_URL}/{user.id}", json={"is_active": False}, headers=admin_headers)

    response = await client.get(ME_URL, headers=user_headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "inactive_user"


# ── Admin: delete ───────────────────────────────────────────────────────


async def test_delete_user_returns_204_then_404(
    client: AsyncClient, user: User, admin_headers: dict[str, str]
) -> None:
    delete_response = await client.delete(f"{USERS_URL}/{user.id}", headers=admin_headers)
    get_response = await client.get(f"{USERS_URL}/{user.id}", headers=admin_headers)

    assert delete_response.status_code == 204
    assert get_response.status_code == 404
