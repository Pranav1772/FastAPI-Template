from typing import Any

import pytest
from pydantic import BaseModel

from app.core.ai.client import LLMClient
from app.core.ai.errors import AIInvalidOutputError
from app.core.ai.providers.local import FakeProvider
from app.core.ai.tools import Tool, run_tool_loop
from app.core.ai.types import LLMRequest, LLMResponse, Message, Role, ToolCall
from app.core.config import AISettings


class WeatherArgs(BaseModel):
    city: str


async def get_weather(args: WeatherArgs) -> dict[str, Any]:
    return {"city": args.city, "temp_c": 30}


WEATHER = Tool("get_weather", "Current weather for a city.", WeatherArgs, get_weather)
REQUEST = LLMRequest(messages=[Message.user("Weather in Pune?")])


def _calls(*calls: ToolCall) -> LLMResponse:
    return LLMResponse(tool_calls=list(calls), finish_reason="tool_calls")


def _client(*replies: str | LLMResponse) -> tuple[LLMClient, FakeProvider]:
    provider = FakeProvider(replies=replies)
    settings = AISettings(_env_file=None, provider="fake")  # type: ignore[call-arg]
    return LLMClient(provider, settings), provider


def test_spec_uses_the_args_model_schema() -> None:
    spec = WEATHER.spec
    assert spec.name == "get_weather"
    assert spec.parameters["properties"]["city"]["type"] == "string"


async def test_loop_runs_tools_and_returns_final_answer() -> None:
    llm, provider = _client(
        _calls(ToolCall(id="c1", name="get_weather", arguments={"city": "Pune"})),
        "It is 30°C in Pune.",
    )
    result = await run_tool_loop(llm, REQUEST, [WEATHER])

    assert result.response.text == "It is 30°C in Pune."
    assert [m.role for m in result.messages] == [
        Role.USER,
        Role.ASSISTANT,
        Role.TOOL,
        Role.ASSISTANT,
    ]
    assert result.messages[2].tool_call_id == "c1"
    assert result.messages[2].content == '{"city": "Pune", "temp_c": 30}'
    assert provider.requests[0].tools == [WEATHER.spec]


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        (ToolCall(id="c1", name="nope"), "no tool named 'nope'"),
        (ToolCall(id="c1", name="get_weather", arguments={}), "invalid arguments: city"),
    ],
)
async def test_bad_calls_send_an_error_back(call: ToolCall, expected: str) -> None:
    llm, _ = _client(_calls(call), "Sorry.")
    result = await run_tool_loop(llm, REQUEST, [WEATHER])
    assert expected in result.messages[2].content
    assert result.response.text == "Sorry."


async def test_loop_stops_after_max_rounds() -> None:
    call = ToolCall(id="c1", name="get_weather", arguments={"city": "Pune"})
    llm, _ = _client(_calls(call), _calls(call))
    with pytest.raises(AIInvalidOutputError):
        await run_tool_loop(llm, REQUEST, [WEATHER], max_rounds=2)


async def test_string_results_are_sent_as_is() -> None:
    async def greet(args: WeatherArgs) -> str:
        return f"hi {args.city}"

    tool = Tool("greet", "", WeatherArgs, greet)
    assert await tool.run({"city": "Pune"}) == "hi Pune"
