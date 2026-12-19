"""Providers that need no network: `echo` for local development and demos,
`fake` for tests."""

import re
from collections.abc import AsyncIterator, Iterable

from app.core.ai.provider import register_provider
from app.core.ai.types import LLMRequest, LLMResponse, Role, StreamEvent, Usage
from app.core.config import AISettings


def _chunks(text: str) -> list[str]:
    """Split into words, keeping the whitespace, so joined chunks equal `text`."""
    return re.findall(r"\S+\s*|\s+", text)


async def _stream_reply(response: LLMResponse) -> AsyncIterator[StreamEvent]:
    for piece in _chunks(response.text):
        yield StreamEvent(type="text", text=piece)
    yield StreamEvent(type="done", response=response)


@register_provider("echo")
class EchoProvider:
    """Replies with the last user message. Lets the whole AI path (endpoints,
    streaming, Celery) run without an API key."""

    name = "echo"

    def __init__(self, settings: AISettings | None = None) -> None:
        self.settings = settings

    def _reply(self, request: LLMRequest) -> LLMResponse:
        text = next(
            (m.content for m in reversed(request.messages) if m.role == Role.USER),
            "",
        )
        prompt_words = sum(len(m.content.split()) for m in request.messages)
        return LLMResponse(
            text=text,
            model=request.model or "echo",
            usage=Usage(input_tokens=prompt_words, output_tokens=len(text.split())),
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        return self._reply(request)

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        async for event in _stream_reply(self._reply(request)):
            yield event

    async def aclose(self) -> None:
        return None


@register_provider("fake")
class FakeProvider:
    """Scripted replies for tests. Each call takes the next item of `replies`:
    a string (the reply text), an LLMResponse, or an exception to raise. When
    the list runs out it answers "fake reply". Every request is kept in
    `requests` so tests can assert on what was sent."""

    name = "fake"

    def __init__(
        self,
        settings: AISettings | None = None,
        replies: Iterable[str | LLMResponse | Exception] = (),
    ) -> None:
        self.settings = settings
        self.replies = list(replies)
        self.requests: list[LLMRequest] = []
        self.closed = False

    def _next(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else "fake reply"
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, str):
            return LLMResponse(
                text=reply,
                model=request.model or "fake",
                usage=Usage(input_tokens=1, output_tokens=len(reply.split())),
            )
        return reply

    async def generate(self, request: LLMRequest) -> LLMResponse:
        return self._next(request)

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        async for event in _stream_reply(self._next(request)):
            yield event

    async def aclose(self) -> None:
        self.closed = True
