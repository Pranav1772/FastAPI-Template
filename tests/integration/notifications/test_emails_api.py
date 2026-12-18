"""Which API actions queue which emails (captured by the `outbox` fixture)."""

from httpx import AsyncClient

from app.modules.notifications.service import EmailJob
from app.modules.notifications.templates import EmailTemplate
from app.modules.users.models import User
from tests.factories.users import DEFAULT_PASSWORD, user_create_payload

REGISTER_URL = "/api/v1/auth/register"
USERS_URL = "/api/v1/users"
ME_URL = f"{USERS_URL}/me"


async def test_register_queues_welcome_email(client: AsyncClient, outbox: list[EmailJob]) -> None:
    payload = user_create_payload(full_name="Alice")

    response = await client.post(REGISTER_URL, json=payload)

    assert response.status_code == 201
    assert outbox == [EmailJob(payload["email"], EmailTemplate.WELCOME, {"full_name": "Alice"})]


async def test_failed_register_queues_nothing(
    client: AsyncClient, user: User, outbox: list[EmailJob]
) -> None:
    response = await client.post(REGISTER_URL, json=user_create_payload(email=user.email))

    assert response.status_code == 409
    assert outbox == []


async def test_admin_created_user_gets_no_welcome_email(
    client: AsyncClient, admin_headers: dict[str, str], outbox: list[EmailJob]
) -> None:
    response = await client.post(USERS_URL, json=user_create_payload(), headers=admin_headers)

    assert response.status_code == 201
    assert outbox == []


async def test_password_change_queues_security_notice(
    client: AsyncClient, user: User, user_headers: dict[str, str], outbox: list[EmailJob]
) -> None:
    response = await client.patch(
        ME_URL,
        json={"password": "brand-new-password", "current_password": DEFAULT_PASSWORD},
        headers=user_headers,
    )

    assert response.status_code == 200
    (job,) = outbox
    assert job.to == user.email
    assert job.template is EmailTemplate.PASSWORD_CHANGED


async def test_admin_password_reset_notifies_the_user(
    client: AsyncClient, user: User, admin_headers: dict[str, str], outbox: list[EmailJob]
) -> None:
    response = await client.patch(
        f"{USERS_URL}/{user.id}", json={"password": "set-by-admin-1"}, headers=admin_headers
    )

    assert response.status_code == 200
    assert [job.template for job in outbox] == [EmailTemplate.PASSWORD_CHANGED]


async def test_profile_update_queues_nothing(
    client: AsyncClient, user_headers: dict[str, str], outbox: list[EmailJob]
) -> None:
    response = await client.patch(ME_URL, json={"full_name": "Renamed"}, headers=user_headers)

    assert response.status_code == 200
    assert outbox == []
