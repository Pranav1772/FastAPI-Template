"""The provider interface and registry.

An adapter is any class with these three methods. Register it by name:

    @register_provider("acme")
    class AcmeProvider:
        def __init__(self, settings: AISettings) -> None: ...
        async def generate(self, request: LLMRequest) -> LLMResponse: ...
        def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]: ...
        async def aclose(self) -> None: ...

or point AI_PROVIDER at it directly ("app.integrations.acme.provider:AcmeProvider"),
which needs no registration. Adapters receive requests with `model` and
`max_tokens` already filled in from the AI_* defaults.
"""

import importlib
from collections.abc import AsyncIterator, Callable
from typing import Protocol

from app.core.ai.errors import AIDisabledError
from app.core.ai.types import LLMRequest, LLMResponse, StreamEvent
from app.core.config import AISettings


class LLMProvider(Protocol):
    name: str

    async def generate(self, request: LLMRequest) -> LLMResponse: ...

    def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        """An async generator: `text` events, then one `done` event."""
        ...

    async def aclose(self) -> None: ...


ProviderFactory = Callable[[AISettings], LLMProvider]

_registry: dict[str, ProviderFactory] = {}


def register_provider[F: ProviderFactory](name: str) -> Callable[[F], F]:
    def decorator(factory: F) -> F:
        _registry[name] = factory
        return factory

    return decorator


def registered_providers() -> list[str]:
    _load_builtin_providers()
    return sorted(_registry)


def _load_builtin_providers() -> None:
    importlib.import_module("app.core.ai.providers")


def _import_factory(path: str) -> ProviderFactory:
    module_name, _, attribute = path.partition(":")
    factory: ProviderFactory = getattr(importlib.import_module(module_name), attribute)
    return factory


def create_provider(settings: AISettings) -> LLMProvider:
    if not settings.enabled:
        raise AIDisabledError
    if ":" in settings.provider:
        return _import_factory(settings.provider)(settings)
    _load_builtin_providers()
    try:
        factory = _registry[settings.provider]
    except KeyError:
        known = ", ".join(sorted(_registry))
        raise ValueError(
            f"Unknown AI_PROVIDER {settings.provider!r}. Use one of: {known}, "
            "or 'package.module:Factory' for a custom adapter."
        ) from None
    return factory(settings)
