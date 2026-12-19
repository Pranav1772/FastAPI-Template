"""Adapter for the OpenAI-style `POST /chat/completions` API.

Many servers speak it: OpenAI, Azure OpenAI, Ollama, vLLM, LM Studio,
OpenRouter, Groq, Together, Mistral, DeepSeek and others. Point AI_BASE_URL
at the server's base URL (the part before /chat/completions):

    AI_PROVIDER=openai_compatible
    AI_BASE_URL=http://host.docker.internal:11434/v1    # Ollama on the host
    AI_MODEL=llama3.2

Calls go through AsyncHttpClient, so they share its timeouts, retries, proxy
and TLS settings, request-id forwarding and log format (host + path only;
prompts and replies are never logged).

`LLMRequest.provider_options` is merged into the JSON body last. A key set to
None removes it, e.g. {"max_tokens": None, "max_completion_tokens": 500} for
OpenAI reasoning models, or {"stream_options": None} for servers that reject it.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.ai.errors import AIInvalidOutputError
from app.core.ai.provider import register_provider
from app.core.ai.types import (
    FinishReason,
    LLMRequest,
    LLMResponse,
    Message,
    Role,
    StreamEvent,
    ToolCall,
    Usage,
)
from app.core.config import AISettings, HttpClientSettings
from app.core.http_client import AsyncHttpClient, ExternalServiceError

SERVICE = "llm"
_UNEXPECTED_REPLY = "The AI provider sent an unexpected reply."

_FINISH_REASONS: dict[str, FinishReason] = {
    "stop": "stop",
    "length": "length",
    "tool_calls": "tool_calls",
    "function_call": "tool_calls",
    "content_filter": "content_filter",
}


def _finish_reason(value: str | None) -> FinishReason:
    return _FINISH_REASONS.get(value or "stop", "other")


def _message_to_wire(message: Message) -> dict[str, Any]:
    if message.role == Role.TOOL:
        return {"role": "tool", "tool_call_id": message.tool_call_id, "content": message.content}
    wire: dict[str, Any] = {"role": message.role.value, "content": message.content}
    if message.tool_calls:
        wire["content"] = message.content or None
        wire["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
            }
            for call in message.tool_calls
        ]
    return wire


def _parse_arguments(raw: str | None, tool_name: str) -> dict[str, Any]:
    try:
        arguments = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise AIInvalidOutputError(f"The model sent invalid arguments for {tool_name}.") from exc
    if not isinstance(arguments, dict):
        raise AIInvalidOutputError(f"The model sent invalid arguments for {tool_name}.")
    return arguments


def _usage(data: dict[str, Any] | None) -> Usage:
    data = data or {}
    return Usage(
        input_tokens=data.get("prompt_tokens") or 0,
        output_tokens=data.get("completion_tokens") or 0,
    )


@register_provider("openai_compatible")
class OpenAICompatibleProvider:
    name = "openai_compatible"

    def __init__(
        self,
        settings: AISettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        http_settings: HttpClientSettings | None = None,
    ) -> None:
        if not settings.base_url:
            raise ValueError("AI_BASE_URL is required when AI_PROVIDER=openai_compatible")
        self.settings = settings
        headers = {}
        if settings.api_key is not None:
            headers["Authorization"] = f"Bearer {settings.api_key.get_secret_value()}"
        self._http = AsyncHttpClient(
            SERVICE,
            base_url=settings.base_url.rstrip("/"),
            headers=headers,
            timeout=settings.timeout_seconds,
            settings=http_settings,
            transport=transport,
        )

    def build_body(self, request: LLMRequest, *, stream: bool = False) -> dict[str, Any]:
        messages = [_message_to_wire(m) for m in request.messages]
        if request.system:
            messages.insert(0, {"role": "system", "content": request.system})
        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "max_tokens": request.max_tokens,
        }
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in request.tools
            ]
        if request.json_schema is not None:
            mode = self.settings.structured_output_mode
            if mode == "json_schema":
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": request.schema_name, "schema": request.json_schema},
                }
            elif mode == "json_object":
                body["response_format"] = {"type": "json_object"}
        if stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        for key, value in request.provider_options.items():
            if value is None:
                body.pop(key, None)
            else:
                body[key] = value
        return body

    async def generate(self, request: LLMRequest) -> LLMResponse:
        # Generating twice has no side effect beyond cost, so retries are allowed.
        response = await self._http.post(
            "/chat/completions", json=self.build_body(request), idempotent=True
        )
        data = response.json()
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ExternalServiceError(SERVICE, _UNEXPECTED_REPLY) from exc
        tool_calls = [
            ToolCall(
                id=call.get("id") or f"call_{index}",
                name=call["function"]["name"],
                arguments=_parse_arguments(
                    call["function"].get("arguments"), call["function"]["name"]
                ),
            )
            for index, call in enumerate(message.get("tool_calls") or [])
        ]
        return LLMResponse(
            text=message.get("content") or "",
            tool_calls=tool_calls,
            finish_reason=_finish_reason(choice.get("finish_reason")),
            model=data.get("model") or request.model or "",
            usage=_usage(data.get("usage")),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        parts: list[str] = []
        calls: dict[int, dict[str, str]] = {}
        finish: FinishReason = "stop"
        usage = Usage()
        model = request.model or ""
        body = self.build_body(request, stream=True)
        async with self._http.stream("POST", "/chat/completions", json=body) as response:
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[len("data:") :].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except json.JSONDecodeError as exc:
                    raise ExternalServiceError(SERVICE, _UNEXPECTED_REPLY) from exc
                if "error" in chunk:
                    raise ExternalServiceError(SERVICE, "The AI provider reported an error.")
                model = chunk.get("model") or model
                if chunk.get("usage"):
                    usage = _usage(chunk["usage"])
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if content := delta.get("content"):
                        parts.append(content)
                        yield StreamEvent(type="text", text=content)
                    for call in delta.get("tool_calls") or []:
                        slot = calls.setdefault(
                            call.get("index", 0), {"id": "", "name": "", "arguments": ""}
                        )
                        slot["id"] = call.get("id") or slot["id"]
                        function = call.get("function") or {}
                        slot["name"] += function.get("name") or ""
                        slot["arguments"] += function.get("arguments") or ""
                    if choice.get("finish_reason"):
                        finish = _finish_reason(choice["finish_reason"])
        tool_calls = [
            ToolCall(
                id=slot["id"] or f"call_{index}",
                name=slot["name"],
                arguments=_parse_arguments(slot["arguments"], slot["name"]),
            )
            for index, slot in sorted(calls.items())
        ]
        yield StreamEvent(
            type="done",
            response=LLMResponse(
                text="".join(parts),
                tool_calls=tool_calls,
                finish_reason=finish,
                model=model,
                usage=usage,
            ),
        )

    async def aclose(self) -> None:
        await self._http.aclose()
