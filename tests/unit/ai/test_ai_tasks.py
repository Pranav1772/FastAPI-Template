from typing import Any

import pytest

from app.core.ai.client import LLMClient
from app.core.ai.providers.local import FakeProvider
from app.core.ai.types import LLMRequest, Message
from app.core.config import AISettings
from app.core.http_client import ExternalServiceUnavailableError
from app.modules.ai import tasks
from app.modules.ai.tasks import generate_task


def test_generate_task_runs_the_request_and_returns_json(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = FakeProvider(replies=["Summary."])
    settings = AISettings(_env_file=None, provider="fake", model="m")  # type: ignore[call-arg]
    monkeypatch.setattr(tasks, "create_llm", lambda: LLMClient(provider, settings))

    request = LLMRequest(messages=[Message.user("Summarise this.")])
    result = generate_task.apply(
        args=(request.model_dump(mode="json"),), kwargs={"feature": "summaries"}
    ).get()

    assert result["text"] == "Summary."
    assert result["model"] == "m"
    assert provider.requests[0].messages[0].content == "Summarise this."
    assert provider.closed


def test_generate_task_retries_when_provider_unavailable() -> None:
    task: Any = generate_task
    assert ExternalServiceUnavailableError in task.autoretry_for
