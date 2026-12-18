"""The real publish path: API → Redis broker, without a worker."""

import json
from collections.abc import AsyncIterator

import pytest
from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.logging_config import request_id_ctx
from app.modules.notifications.service import EmailJob, enqueue_email
from app.modules.notifications.templates import EmailTemplate
from app.worker.queues import TaskQueue


@pytest.fixture
async def broker(_database: None) -> AsyncIterator[Redis]:
    client = Redis.from_url(get_settings().celery.broker_url, decode_responses=True)
    await client.delete(TaskQueue.EMAILS.value)
    yield client
    await client.delete(TaskQueue.EMAILS.value)
    await client.aclose()


async def test_enqueue_publishes_to_emails_queue_with_request_id(broker: Redis) -> None:
    token = request_id_ctx.set("req-email-1")
    try:
        await enqueue_email(EmailJob("a@example.com", EmailTemplate.WELCOME, {"full_name": "A"}))
    finally:
        request_id_ctx.reset(token)

    raw = await broker.lpop(TaskQueue.EMAILS.value)
    assert raw is not None, "nothing was published to the emails queue"
    headers = json.loads(raw)["headers"]
    assert headers["task"] == "notifications.send_email"
    assert headers["request_id"] == "req-email-1"
