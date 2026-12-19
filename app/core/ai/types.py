"""Provider-neutral request and response shapes.

Every adapter converts these to and from its provider's wire format, so
feature code never depends on one vendor. They are Pydantic models, so they
also travel through Celery as plain JSON (`model_dump(mode="json")`).

Anything a provider offers beyond this common ground (reasoning settings,
caching, safety options, ...) goes in `LLMRequest.provider_options`; the
adapter passes it through unchanged.
"""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    # The result of a tool call, answering the assistant message that asked for it.
    TOOL = "tool"


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class Message(BaseModel):
    role: Role
    content: str = ""
    # Assistant messages only: tools the model asked to run.
    tool_calls: list[ToolCall] = Field(default_factory=list)
    # Tool messages only: the ToolCall.id this result answers.
    tool_call_id: str | None = None

    @classmethod
    def user(cls, content: str) -> "Message":
        return cls(role=Role.USER, content=content)

    @classmethod
    def assistant(cls, content: str, tool_calls: list[ToolCall] | None = None) -> "Message":
        return cls(role=Role.ASSISTANT, content=content, tool_calls=tool_calls or [])

    @classmethod
    def tool_result(cls, tool_call_id: str, content: str) -> "Message":
        return cls(role=Role.TOOL, content=content, tool_call_id=tool_call_id)


class ToolSpec(BaseModel):
    """A function the model may ask to call. `parameters` is a JSON Schema object."""

    name: str
    description: str = ""
    parameters: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})


class LLMRequest(BaseModel):
    messages: list[Message]
    system: str | None = None
    # None = the AI_* defaults.
    model: str | None = None
    max_tokens: int | None = None
    temperature: float | None = None
    # Ask for JSON matching this schema (see LLMClient.generate_structured).
    json_schema: dict[str, Any] | None = None
    schema_name: str = "response"
    tools: list[ToolSpec] = Field(default_factory=list)
    # Passed to the provider as-is, for features outside the common ground.
    provider_options: dict[str, Any] = Field(default_factory=dict)


FinishReason = Literal["stop", "length", "tool_calls", "content_filter", "other"]


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class LLMResponse(BaseModel):
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    finish_reason: FinishReason = "stop"
    model: str = ""
    usage: Usage = Field(default_factory=Usage)

    def to_message(self) -> Message:
        """This reply as a message, to append to the conversation."""
        return Message.assistant(self.text, self.tool_calls)


class StreamEvent(BaseModel):
    """`text` events carry the next piece of the reply; the last event is
    `done` and carries the complete response (text, tool calls, usage)."""

    type: Literal["text", "done"]
    text: str = ""
    response: LLMResponse | None = None
