import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.core.ai.errors import AIInvalidOutputError
from app.core.ai.providers.openai_compatible import OpenAICompatibleProvider
from app.core.ai.types import LLMRequest, Message, ToolCall, ToolSpec
from app.core.config import AISettings, HttpClientSettings
from app.core.http_client import ExternalServiceError, ExternalServiceUnavailableError

HTTP = HttpClientSettings(_env_file=None, max_retries=0, trust_env=False)  # type: ignore[call-arg]


def _settings(**overrides: Any) -> AISettings:
    values: dict[str, Any] = {
        "provider": "openai_compatible",
        "base_url": "https://llm.example.com/v1/",
        "api_key": "sk-test",
        "model": "test-model",
    }
    return AISettings(_env_file=None, **(values | overrides))  # type: ignore[call-arg]


def _provider(
    handler: Callable[[httpx.Request], httpx.Response], **overrides: Any
) -> tuple[OpenAICompatibleProvider, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    provider = OpenAICompatibleProvider(
        _settings(**overrides), transport=httpx.MockTransport(record), http_settings=HTTP
    )
    return provider, seen


def _completion(message: dict[str, Any], finish_reason: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "test-model-2026",
            "choices": [{"message": message, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3},
        },
    )


REQUEST = LLMRequest(
    system="Be brief.", messages=[Message.user("Hi")], model="test-model", max_tokens=50
)


def test_requires_base_url() -> None:
    with pytest.raises(ValueError, match="AI_BASE_URL"):
        OpenAICompatibleProvider(_settings(base_url=""))


async def test_generate_sends_chat_completion_and_parses_reply() -> None:
    provider, seen = _provider(lambda _: _completion({"role": "assistant", "content": "Hello!"}))
    response = await provider.generate(REQUEST)

    request = seen[0]
    assert request.url == "https://llm.example.com/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer sk-test"
    body = json.loads(request.content)
    assert body["model"] == "test-model"
    assert body["max_tokens"] == 50
    assert body["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Hi"},
    ]
    assert "temperature" not in body
    assert response.text == "Hello!"
    assert response.model == "test-model-2026"
    assert response.finish_reason == "stop"
    assert (response.usage.input_tokens, response.usage.output_tokens) == (12, 3)


async def test_no_api_key_sends_no_authorization_header() -> None:
    provider, seen = _provider(lambda _: _completion({"content": "ok"}), api_key=None)
    await provider.generate(REQUEST)
    assert "Authorization" not in seen[0].headers


def test_tools_and_tool_messages_are_mapped() -> None:
    provider, _ = _provider(lambda _: _completion({}))
    body = provider.build_body(
        LLMRequest(
            messages=[
                Message.user("Weather in Pune?"),
                Message.assistant(
                    "", [ToolCall(id="c1", name="get_weather", arguments={"city": "Pune"})]
                ),
                Message.tool_result("c1", '{"temp_c": 30}'),
            ],
            tools=[ToolSpec(name="get_weather", description="Weather.")],
            temperature=0.2,
        )
    )
    assert body["temperature"] == 0.2
    assert body["tools"][0]["function"]["name"] == "get_weather"
    assistant, tool = body["messages"][1], body["messages"][2]
    assert assistant["content"] is None
    assert assistant["tool_calls"][0]["function"] == {
        "name": "get_weather",
        "arguments": '{"city": "Pune"}',
    }
    assert tool == {"role": "tool", "tool_call_id": "c1", "content": '{"temp_c": 30}'}


async def test_tool_calls_in_reply_are_parsed() -> None:
    provider, _ = _provider(
        lambda _: _completion(
            {
                "content": None,
                "tool_calls": [
                    {
                        "id": "c9",
                        "type": "function",
                        "function": {"name": "lookup", "arguments": '{"id": 7}'},
                    }
                ],
            },
            finish_reason="tool_calls",
        )
    )
    response = await provider.generate(REQUEST)
    assert response.text == ""
    assert response.finish_reason == "tool_calls"
    assert response.tool_calls == [ToolCall(id="c9", name="lookup", arguments={"id": 7})]


async def test_invalid_tool_arguments_raise_invalid_output() -> None:
    provider, _ = _provider(
        lambda _: _completion(
            {"tool_calls": [{"id": "c1", "function": {"name": "x", "arguments": "{oops"}}]}
        )
    )
    with pytest.raises(AIInvalidOutputError):
        await provider.generate(REQUEST)


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("json_schema", {"type": "json_schema", "json_schema": {"name": "Out", "schema": {}}}),
        ("json_object", {"type": "json_object"}),
        ("prompt", None),
    ],
)
def test_structured_output_modes(mode: str, expected: dict[str, Any] | None) -> None:
    provider, _ = _provider(lambda _: _completion({}), structured_output_mode=mode)
    body = provider.build_body(REQUEST.model_copy(update={"json_schema": {}, "schema_name": "Out"}))
    assert body.get("response_format") == expected


def test_provider_options_are_merged_and_none_removes_a_key() -> None:
    provider, _ = _provider(lambda _: _completion({}))
    body = provider.build_body(
        REQUEST.model_copy(
            update={"provider_options": {"max_tokens": None, "max_completion_tokens": 9, "seed": 1}}
        )
    )
    assert "max_tokens" not in body
    assert body["max_completion_tokens"] == 9
    assert body["seed"] == 1


async def test_error_status_raises_external_service_error() -> None:
    provider, _ = _provider(lambda _: httpx.Response(400, json={"error": {"message": "bad"}}))
    with pytest.raises(ExternalServiceError) as info:
        await provider.generate(REQUEST)
    assert info.value.upstream_status == 400


async def test_overloaded_raises_unavailable() -> None:
    provider, _ = _provider(lambda _: httpx.Response(503))
    with pytest.raises(ExternalServiceUnavailableError):
        await provider.generate(REQUEST)


async def test_unexpected_reply_shape_raises_external_service_error() -> None:
    provider, _ = _provider(lambda _: httpx.Response(200, json={"choices": []}))
    with pytest.raises(ExternalServiceError, match="unexpected"):
        await provider.generate(REQUEST)


def _sse(*chunks: dict[str, Any] | str) -> httpx.Response:
    lines = [
        f"data: {chunk if isinstance(chunk, str) else json.dumps(chunk)}\n\n" for chunk in chunks
    ]
    return httpx.Response(
        200,
        content=": keep-alive\n\n" + "".join(lines),
        headers={"content-type": "text/event-stream"},
    )


async def test_stream_yields_text_then_done() -> None:
    provider, seen = _provider(
        lambda _: _sse(
            {"model": "m1", "choices": [{"delta": {"role": "assistant", "content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}},
            "[DONE]",
        )
    )
    events = [event async for event in provider.stream(REQUEST)]

    body = json.loads(seen[0].content)
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert [e.text for e in events if e.type == "text"] == ["Hel", "lo"]
    done = events[-1]
    assert done.type == "done" and done.response is not None
    assert done.response.text == "Hello"
    assert done.response.model == "m1"
    assert done.response.usage.output_tokens == 2


async def test_stream_assembles_tool_calls_from_pieces() -> None:
    provider, _ = _provider(
        lambda _: _sse(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "c1",
                                    "function": {"name": "look", "arguments": ""},
                                }
                            ]
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {"index": 0, "function": {"name": "up", "arguments": '{"q":'}}
                            ]
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "delta": {"tool_calls": [{"index": 0, "function": {"arguments": ' "x"}'}}]},
                        "finish_reason": "tool_calls",
                    }
                ]
            },
            "[DONE]",
        )
    )
    events = [event async for event in provider.stream(REQUEST)]
    response = events[-1].response
    assert response is not None
    assert response.finish_reason == "tool_calls"
    assert response.tool_calls == [ToolCall(id="c1", name="lookup", arguments={"q": "x"})]


async def test_stream_error_status_raises_before_any_event() -> None:
    provider, _ = _provider(lambda _: httpx.Response(401, json={"error": "bad key"}))
    with pytest.raises(ExternalServiceError) as info:
        async for _ in provider.stream(REQUEST):
            pass
    assert info.value.upstream_status == 401


async def test_stream_error_chunk_raises() -> None:
    provider, _ = _provider(lambda _: _sse({"error": {"message": "overloaded"}}))
    with pytest.raises(ExternalServiceError):
        async for _ in provider.stream(REQUEST):
            pass


async def test_aclose_closes_http_client() -> None:
    provider, _ = _provider(lambda _: _completion({}))
    await provider.aclose()
    assert provider._http._http.is_closed
