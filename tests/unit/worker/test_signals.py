from types import SimpleNamespace
from typing import Any

import pytest

from app.core.logging_config import request_id_ctx
from app.worker.signals import (
    REQUEST_ID_HEADER,
    attach_request_id,
    bind_request_id,
    unbind_request_id,
)
from app.worker.tasks import ping


@pytest.fixture
def request_id() -> Any:
    token = request_id_ctx.set("req-123")
    yield "req-123"
    request_id_ctx.reset(token)


def _task(**request: Any) -> Any:
    return SimpleNamespace(request=SimpleNamespace(**request))


def test_publish_copies_the_current_request_id(request_id: str) -> None:
    headers: dict[str, Any] = {}
    attach_request_id(headers=headers)
    assert headers[REQUEST_ID_HEADER] == request_id


def test_publish_keeps_an_explicit_request_id(request_id: str) -> None:
    headers = {REQUEST_ID_HEADER: "explicit"}
    attach_request_id(headers=headers)
    assert headers[REQUEST_ID_HEADER] == "explicit"


def test_publish_outside_a_request_adds_nothing() -> None:
    headers: dict[str, Any] = {}
    attach_request_id(headers=headers)
    assert headers == {}


@pytest.mark.parametrize(
    "task",
    [_task(request_id="from-api"), _task(headers={"request_id": "from-api"})],
    ids=["top-level-header", "nested-headers"],
)
def test_worker_binds_the_incoming_request_id(task: Any) -> None:
    bind_request_id(task_id="task-1", task=task)
    assert request_id_ctx.get() == "from-api"
    unbind_request_id(task_id="task-1")
    assert request_id_ctx.get() is None


def test_worker_falls_back_to_the_task_id() -> None:
    bind_request_id(task_id="task-2", task=_task())
    assert request_id_ctx.get() == "task-2"
    unbind_request_id(task_id="task-2")
    assert request_id_ctx.get() is None


def test_ping_runs_eagerly_with_request_id_bound() -> None:
    result = ping.apply(task_id="task-3")
    assert result.get() == {"status": "pong", "request_id": "task-3"}
    assert request_id_ctx.get() is None


def test_ping_sees_the_propagated_request_id() -> None:
    result = ping.apply(headers={REQUEST_ID_HEADER: "req-abc"})
    assert result.get()["request_id"] == "req-abc"
