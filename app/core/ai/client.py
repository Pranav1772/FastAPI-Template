"""LLMClient: what feature code calls. It wraps whichever provider AI_PROVIDER
selects and adds what every provider needs:

  * AI_* defaults (model, max_tokens, temperature) filled into each request.
  * One log line per call on the `app.ai` logger: provider, model, feature,
    user, tokens, duration, finish reason. Prompts and replies are never
    logged; they often hold personal data.
  * `generate_structured()`: a validated Pydantic object instead of text.

In API code use the shared client:

    async def summarize(llm: LLMDep) -> ...:
        response = await llm.generate(LLMRequest(messages=[Message.user(text)]))

In Celery tasks create one per task (each task runs in its own event loop):

    async with create_llm() as llm:
        ...
"""

import json
import logging
import re
import time
from collections.abc import AsyncIterator
from types import TracebackType
from typing import Annotated, Self

from fastapi import Depends
from pydantic import BaseModel, ValidationError

from app.core.ai.errors import AIInvalidOutputError
from app.core.ai.provider import LLMProvider, create_provider
from app.core.ai.types import LLMRequest, LLMResponse, Message, StreamEvent
from app.core.config import AISettings, get_settings

logger = logging.getLogger("app.ai")

_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def _extract_json(text: str) -> str:
    """Models often wrap JSON in a code fence or a sentence; keep the object."""
    text = text.strip()
    if match := _FENCE.match(text):
        text = match.group(1)
    if not text.startswith(("{", "[")):
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    return text


def describe_validation_errors(exc: ValidationError) -> str:
    problems = [
        f"{'.'.join(str(part) for part in error['loc']) or 'root'}: {error['msg']}"
        for error in exc.errors(include_input=False, include_url=False)
    ]
    return "; ".join(problems)[:1000]


class LLMClient:
    def __init__(self, provider: LLMProvider, settings: AISettings) -> None:
        self.provider = provider
        self.settings = settings

    def prepare(self, request: LLMRequest) -> LLMRequest:
        """The request with AI_* defaults filled in, as the provider receives it."""
        return request.model_copy(
            update={
                "model": request.model or self.settings.model or None,
                "max_tokens": request.max_tokens or self.settings.max_tokens,
                "temperature": (
                    request.temperature
                    if request.temperature is not None
                    else self.settings.temperature
                ),
            }
        )

    async def generate(
        self, request: LLMRequest, *, feature: str = "default", user_id: str | None = None
    ) -> LLMResponse:
        """`feature` and `user_id` only label the log line, for usage reports."""
        prepared = self.prepare(request)
        started = time.perf_counter()
        try:
            response = await self.provider.generate(prepared)
        except Exception as exc:
            self._log(prepared, started, feature, user_id, error=exc)
            raise
        self._log(prepared, started, feature, user_id, response=response)
        return response

    async def stream(
        self, request: LLMRequest, *, feature: str = "default", user_id: str | None = None
    ) -> AsyncIterator[StreamEvent]:
        """`text` events as the reply is written, then one `done` event."""
        prepared = self.prepare(request)
        started = time.perf_counter()
        try:
            async for event in self.provider.stream(prepared):
                if event.type == "done":
                    self._log(prepared, started, feature, user_id, response=event.response)
                yield event
        except Exception as exc:
            self._log(prepared, started, feature, user_id, error=exc)
            raise

    async def generate_structured[M: BaseModel](
        self,
        request: LLMRequest,
        schema: type[M],
        *,
        feature: str = "default",
        user_id: str | None = None,
        retries: int | None = None,
    ) -> M:
        """Ask for JSON matching `schema` and return it validated.

        Works with any model: the schema is sent as a provider feature where
        supported (AI_STRUCTURED_OUTPUT_MODE) and always as an instruction too.
        An invalid reply is sent back with the validation errors, up to
        `retries` times (default AI_STRUCTURED_OUTPUT_RETRIES); after that
        AIInvalidOutputError (502)."""
        json_schema = schema.model_json_schema()
        instruction = (
            "Reply with only a JSON object, with no other text, that matches this "
            f"JSON Schema:\n{json.dumps(json_schema)}"
        )
        current = request.model_copy(
            update={
                "system": f"{request.system}\n\n{instruction}" if request.system else instruction,
                "json_schema": json_schema,
                "schema_name": schema.__name__,
            }
        )
        attempts = 1 + (self.settings.structured_output_retries if retries is None else retries)
        for attempt in range(1, attempts + 1):
            response = await self.generate(current, feature=feature, user_id=user_id)
            try:
                return schema.model_validate_json(_extract_json(response.text))
            except ValidationError as exc:
                if attempt == attempts:
                    raise AIInvalidOutputError from exc
                logger.warning(
                    "AI reply did not match %s, asking again (attempt %d)",
                    schema.__name__,
                    attempt,
                    extra={"feature": feature, "ai_schema": schema.__name__},
                )
                current = current.model_copy(
                    update={
                        "messages": [
                            *current.messages,
                            response.to_message(),
                            Message.user(
                                f"That reply was not valid: {describe_validation_errors(exc)}. "
                                "Reply again with only the corrected JSON object."
                            ),
                        ]
                    }
                )
        raise AssertionError("unreachable")  # pragma: no cover

    def _log(
        self,
        request: LLMRequest,
        started: float,
        feature: str,
        user_id: str | None,
        *,
        response: LLMResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        model = (response.model if response else "") or request.model or ""
        extra = {
            "ai_provider": self.provider.name,
            "ai_model": model,
            "feature": feature,
            "user_id": user_id,
            "duration_ms": duration_ms,
            "input_tokens": response.usage.input_tokens if response else None,
            "output_tokens": response.usage.output_tokens if response else None,
            "finish_reason": response.finish_reason if response else None,
            "error": type(error).__name__ if error else None,
        }
        if error is not None:
            logger.warning(
                "AI %s %s failed: %s (%.0f ms)",
                self.provider.name,
                model,
                type(error).__name__,
                duration_ms,
                extra=extra,
            )
            return
        assert response is not None
        logger.info(
            "AI %s %s %s: %d in / %d out tokens (%.0f ms)",
            self.provider.name,
            model,
            response.finish_reason,
            response.usage.input_tokens,
            response.usage.output_tokens,
            duration_ms,
            extra=extra,
        )

    async def aclose(self) -> None:
        await self.provider.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()


def create_llm(settings: AISettings | None = None) -> LLMClient:
    """A new client with its own connections. Raises AIDisabledError when
    AI_PROVIDER is empty."""
    settings = settings or get_settings().ai
    return LLMClient(create_provider(settings), settings)


_client: LLMClient | None = None


def get_llm() -> LLMClient:
    """The API process's shared client (one connection pool)."""
    global _client
    if _client is None:
        _client = create_llm()
    return _client


async def close_llm() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


LLMDep = Annotated[LLMClient, Depends(get_llm)]
