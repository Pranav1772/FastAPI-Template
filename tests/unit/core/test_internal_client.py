import json

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import InternalSettings
from app.core.internal_auth import decode_service_token
from app.core.internal_client import InternalApiClient, InternalApiError
from app.core.logging_config import request_id_ctx

SETTINGS = InternalSettings(  # type: ignore[call-arg]
    _env_file=None, api_url="http://api:8000", secret_key=SecretStr("i" * 48)
)


def _client(handler: httpx.MockTransport) -> InternalApiClient:
    return InternalApiClient(SETTINGS, "worker", transport=handler)


def test_sends_service_token_and_request_id() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"status": "ok"})

    token = request_id_ctx.set("req-77")
    try:
        with _client(httpx.MockTransport(handler)) as api:
            assert api.get("/internal/ping") == {"status": "ok"}
    finally:
        request_id_ctx.reset(token)

    (request,) = seen
    assert str(request.url) == "http://api:8000/internal/ping"
    assert request.headers["X-Request-ID"] == "req-77"
    scheme, _, bearer = request.headers["Authorization"].partition(" ")
    assert scheme == "Bearer"
    assert decode_service_token(bearer, SETTINGS).service == "worker"


def test_post_sends_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, json=json.loads(request.content))

    with _client(httpx.MockTransport(handler)) as api:
        assert api.post("/internal/echo", json={"a": 1}) == {"a": 1}


def test_error_envelope_becomes_internal_api_error() -> None:
    body = {"error": {"code": "service_not_allowed", "message": "No.", "details": None}}
    transport = httpx.MockTransport(lambda _: httpx.Response(403, json=body))

    with _client(transport) as api, pytest.raises(InternalApiError) as exc_info:
        api.get("/internal/ping")

    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "service_not_allowed"


def test_non_json_error() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(502, text="Bad Gateway"))

    with _client(transport) as api, pytest.raises(InternalApiError) as exc_info:
        api.get("/internal/ping")

    assert exc_info.value.code == "unexpected_response"


def test_ignores_proxy_environment_variables() -> None:
    assert _client(httpx.MockTransport(lambda _: httpx.Response(204)))._http.trust_env is False
