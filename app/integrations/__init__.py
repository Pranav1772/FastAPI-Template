"""Clients for third-party APIs, one package per provider.

    app/integrations/<provider>/
        settings.py   # <PROVIDER>_* env vars (base URL, API key as SecretStr)
        schemas.py    # Pydantic models for the provider's requests and responses
        client.py     # wraps HttpClient / AsyncHttpClient from app.core.http_client

Call providers from services or Celery tasks, never from routers. Prefer
Celery tasks for anything slow or unreliable: the worker retries, the user
does not wait.

AI model providers
------------------
Any OpenAI-compatible server already works with AI_PROVIDER=openai_compatible.
For anything else (a vendor SDK, a different HTTP API), write an adapter:

    app/integrations/<provider>/ai.py

    class AcmeProvider:
        name = "acme"

        def __init__(self, settings: AISettings) -> None:
            ...  # read AI_MODEL / AI_API_KEY / AI_BASE_URL, create the client

        async def generate(self, request: LLMRequest) -> LLMResponse:
            ...  # convert request -> provider call -> LLMResponse

        async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
            ...  # yield StreamEvent(type="text", ...) pieces, then type="done"

        async def aclose(self) -> None:
            ...

and select it with AI_PROVIDER=app.integrations.<provider>.ai:AcmeProvider.
Map the provider's errors to the ExternalService* errors in app.core.http_client
(unavailable / timeout are retried by Celery tasks), never log prompts or
replies, and use `request.provider_options` for provider-only features.
Test it like tests/unit/core/ai/test_openai_compatible.py does.
"""
