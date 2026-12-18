import pytest

from app.modules.notifications.service import EmailJob, NotificationService
from app.modules.notifications.templates import EmailTemplate


@pytest.fixture
def outbox() -> list[EmailJob]:
    return []


@pytest.fixture
def service(outbox: list[EmailJob]) -> NotificationService:
    async def capture(job: EmailJob) -> None:
        outbox.append(job)

    return NotificationService(capture)


async def test_send_welcome_queues_the_welcome_template(
    service: NotificationService, outbox: list[EmailJob]
) -> None:
    await service.send_welcome(email="a@example.com", full_name=None)

    assert outbox == [EmailJob("a@example.com", EmailTemplate.WELCOME, {"full_name": ""})]


async def test_send_password_changed_includes_a_timestamp(
    service: NotificationService, outbox: list[EmailJob]
) -> None:
    await service.send_password_changed(email="a@example.com", full_name="Alice")

    (job,) = outbox
    assert job.template is EmailTemplate.PASSWORD_CHANGED
    assert job.context["full_name"] == "Alice"
    assert job.context["changed_at"].endswith("UTC")


async def test_queue_failure_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    async def broken(job: EmailJob) -> None:
        raise ConnectionError("broker down")

    await NotificationService(broken).send_welcome(email="a@example.com", full_name="A")

    assert "Could not queue email" in caplog.text
