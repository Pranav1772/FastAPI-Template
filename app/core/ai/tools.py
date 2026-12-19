"""Let a model call your functions ("tool use" / "function calling").

Describe each tool's arguments with a Pydantic model; the model's arguments
are validated before your handler runs:

    class WeatherArgs(BaseModel):
        city: str

    async def get_weather(args: WeatherArgs) -> dict[str, Any]:
        return {"city": args.city, "temp_c": 21}

    weather = Tool("get_weather", "Current weather for a city.", WeatherArgs, get_weather)
    result = await run_tool_loop(llm, request, [weather])
    result.response.text   # the final answer

Build tools per request when they touch user data, so each handler closes
over the current user and checks permissions itself. Never let a tool do
more than the user could do through the API.
"""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.ai.client import LLMClient, describe_validation_errors
from app.core.ai.errors import AIInvalidOutputError
from app.core.ai.types import LLMRequest, LLMResponse, Message, ToolSpec

logger = logging.getLogger("app.ai")


@dataclass(frozen=True, slots=True)
class Tool[A: BaseModel]:
    name: str
    description: str
    args_model: type[A]
    handler: Callable[[A], Awaitable[Any]]

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description=self.description,
            parameters=self.args_model.model_json_schema(),
        )

    async def run(self, arguments: dict[str, Any]) -> str:
        """Validate the model's arguments and run the handler. Strings are
        returned as they are; anything else is sent back as JSON."""
        result = await self.handler(self.args_model.model_validate(arguments))
        return result if isinstance(result, str) else json.dumps(result, default=str)


@dataclass(slots=True)
class ToolLoopResult:
    response: LLMResponse
    # The whole conversation, including tool calls and results; append the
    # next user message to it to continue.
    messages: list[Message] = field(default_factory=list)


async def run_tool_loop(
    llm: LLMClient,
    request: LLMRequest,
    tools: list[Tool[Any]],
    *,
    max_rounds: int = 5,
    feature: str = "tools",
    user_id: str | None = None,
) -> ToolLoopResult:
    """Call the model, run the tools it asks for, send back the results, and
    repeat until it answers without a tool call (at most `max_rounds` calls).

    A tool that gets invalid arguments or does not exist sends an error back
    to the model, so it can correct itself. Other exceptions propagate."""
    by_name = {tool.name: tool for tool in tools}
    messages = list(request.messages)
    for _ in range(max_rounds):
        response = await llm.generate(
            request.model_copy(
                update={"messages": messages, "tools": [tool.spec for tool in tools]}
            ),
            feature=feature,
            user_id=user_id,
        )
        messages.append(response.to_message())
        if not response.tool_calls:
            return ToolLoopResult(response=response, messages=messages)
        for call in response.tool_calls:
            tool = by_name.get(call.name)
            if tool is None:
                result = f"Error: there is no tool named {call.name!r}."
            else:
                try:
                    result = await tool.run(call.arguments)
                except ValidationError as exc:
                    result = f"Error: invalid arguments: {describe_validation_errors(exc)}"
            logger.info(
                "AI tool %s called", call.name, extra={"feature": feature, "tool": call.name}
            )
            messages.append(Message.tool_result(call.id, result))
    raise AIInvalidOutputError(f"The model was still calling tools after {max_rounds} rounds.")
