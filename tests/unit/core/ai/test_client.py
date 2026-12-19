import logging
from typing import Any

import pytest
from pydantic import BaseModel

from app.core.ai.client import LLMClient, create_llm
from app.core.ai.errors import AIDisabledError, AIInvalidOutputError
from app.core.ai.provider import create_provider, registered_providers
from app.core.ai.providers.local import EchoProvider, FakeProvider
from app.core.ai.types import LLMRequest, LLMResponse, Message, Role
from app.core.config import AISettings
from app.core.http_client import ExternalServiceUnavailableError


def _settings(**values: Any) -> AISettings:
    return AISettings(_env_file=None, **values)  # type: ignore[call-arg]


def _client(*replies: str | LLMResponse | Exception, **settings: Any) -> LLMClient:
    values: dict[str, Any] = {"provider": "fake", "model": "default-model", "max_tokens": 256}
    return LLMClient(FakeProvider(replies=replies), _settings(**(values | settings)))


def _fake(client: LLMClient) -> FakeProvider:
    assert isinstance(client.provider, FakeProvider)
    return client.provider


SECRET = "my card number is 4111"


# ── Provider registry ───────────────────────────────────────────────────


def test_builtin_providers_are_registered() -> None:
    assert {"openai_compatible", "echo", "fake"} <= set(registered_providers())


def test_empty_provider_means_disabled() -> None:
    assert not _settings().enabled
    with pytest.raises(AIDisabledError):
        create_provider(_settings())


def test_empty_api_key_means_no_key() -> None:
    assert _settings(api_key="").api_key is None


def test_create_provider_by_name() -> None:
    assert isinstance(create_provider(_settings(provider="echo")), EchoProvider)


def test_create_provider_from_dotted_path() -> None:
    provider = create_provider(_settings(provider="app.core.ai.providers.local:FakeProvider"))
    assert isinstance(provider, FakeProvider)


def test_unknown_provider_lists_known_names() -> None:
    with pytest.raises(ValueError, match="openai_compatible"):
        create_provider(_settings(provider="nope"))


def test_create_llm_uses_given_settings() -> None:
    llm = create_llm(_settings(provider="echo", model="m"))
    assert isinstance(llm.provider, EchoProvider)
    assert llm.settings.model == "m"


# ── Defaults and logging ────────────────────────────────────────────────


async def test_defaults_are_filled_in() -> None:
    client = _client("hi", temperature=0.3)
    await client.generate(LLMRequest(messages=[Message.user("x")]))
    sent = _fake(client).requests[0]
    assert (sent.model, sent.max_tokens, sent.temperature) == ("default-model", 256, 0.3)


async def test_request_values_win_over_defaults() -> None:
    client = _client("hi", temperature=0.3)
    await client.generate(
        LLMRequest(messages=[Message.user("x")], model="other", max_tokens=9, temperature=0)
    )
    sent = _fake(client).requests[0]
    assert (sent.model, sent.max_tokens, sent.temperature) == ("other", 9, 0)


async def test_success_is_logged_without_prompt_or_reply(caplog: pytest.LogCaptureFixture) -> None:
    client = _client(f"reply mentioning {SECRET}")
    with caplog.at_level(logging.INFO, logger="app.ai"):
        await client.generate(
            LLMRequest(messages=[Message.user(SECRET)]), feature="summaries", user_id="u-1"
        )

    record = caplog.records[-1]
    assert record.levelno == logging.INFO
    assert record.__dict__["feature"] == "summaries"
    assert record.__dict__["user_id"] == "u-1"
    assert record.__dict__["output_tokens"] == 7
    assert SECRET not in caplog.text


async def test_failure_is_logged_and_reraised(caplog: pytest.LogCaptureFixture) -> None:
    client = _client(ExternalServiceUnavailableError("llm"))
    with (
        caplog.at_level(logging.INFO, logger="app.ai"),
        pytest.raises(ExternalServiceUnavailableError),
    ):
        await client.generate(LLMRequest(messages=[Message.user("x")]))
    assert caplog.records[-1].__dict__["error"] == "ExternalServiceUnavailableError"


async def test_stream_yields_pieces_and_logs_once(caplog: pytest.LogCaptureFixture) -> None:
    client = _client("one two three")
    with caplog.at_level(logging.INFO, logger="app.ai"):
        events = [e async for e in client.stream(LLMRequest(messages=[Message.user("x")]))]

    assert "".join(e.text for e in events if e.type == "text") == "one two three"
    assert events[-1].type == "done"
    assert len([r for r in caplog.records if r.name == "app.ai"]) == 1


async def test_stream_failure_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    client = _client(ExternalServiceUnavailableError("llm"))
    with (
        caplog.at_level(logging.INFO, logger="app.ai"),
        pytest.raises(ExternalServiceUnavailableError),
    ):
        async for _ in client.stream(LLMRequest(messages=[Message.user("x")])):
            pass
    assert caplog.records[-1].levelno == logging.WARNING


async def test_context_manager_closes_provider() -> None:
    async with _client() as client:
        pass
    assert _fake(client).closed


# ── Structured output ───────────────────────────────────────────────────


class Sentiment(BaseModel):
    label: str
    score: float


async def test_structured_output_is_validated() -> None:
    client = _client('{"label": "positive", "score": 0.9}')
    result = await client.generate_structured(
        LLMRequest(system="Classify.", messages=[Message.user("Great!")]), Sentiment
    )
    assert result == Sentiment(label="positive", score=0.9)
    sent = _fake(client).requests[0]
    assert sent.json_schema == Sentiment.model_json_schema()
    assert sent.schema_name == "Sentiment"
    assert sent.system is not None
    assert sent.system.startswith("Classify.") and '"score"' in sent.system


@pytest.mark.parametrize(
    "reply",
    [
        '```json\n{"label": "neutral", "score": 0.5}\n```',
        'Sure! Here it is: {"label": "neutral", "score": 0.5} Hope that helps.',
    ],
)
async def test_structured_output_unwraps_fences_and_prose(reply: str) -> None:
    client = _client(reply)
    result = await client.generate_structured(LLMRequest(messages=[Message.user("x")]), Sentiment)
    assert result.label == "neutral"


async def test_structured_output_retries_with_the_errors() -> None:
    client = _client('{"label": "positive"}', '{"label": "positive", "score": 1}')
    result = await client.generate_structured(
        LLMRequest(messages=[Message.user("x")]), Sentiment, retries=1
    )
    assert result.score == 1

    retry = _fake(client).requests[1]
    assert [m.role for m in retry.messages] == [Role.USER, Role.ASSISTANT, Role.USER]
    assert "score" in retry.messages[-1].content


async def test_structured_output_gives_up_after_retries() -> None:
    client = _client("not json", "still not json", structured_output_retries=1)
    with pytest.raises(AIInvalidOutputError):
        await client.generate_structured(LLMRequest(messages=[Message.user("x")]), Sentiment)
    assert len(_fake(client).requests) == 2


# ── Local providers ─────────────────────────────────────────────────────


async def test_echo_returns_last_user_message() -> None:
    provider = EchoProvider()
    response = await provider.generate(
        LLMRequest(messages=[Message.user("first"), Message.assistant("a"), Message.user("last")])
    )
    assert response.text == "last"
    assert response.model == "echo"
    events = [e async for e in provider.stream(LLMRequest(messages=[Message.user("a b")]))]
    assert [e.text for e in events[:-1]] == ["a ", "b"]
    await provider.aclose()


async def test_fake_returns_given_responses_then_default() -> None:
    scripted = LLMResponse(text="scripted", model="m")
    provider = FakeProvider(replies=[scripted])
    request = LLMRequest(messages=[Message.user("x")])
    assert await provider.generate(request) is scripted
    assert (await provider.generate(request)).text == "fake reply"
    assert len(provider.requests) == 2
