import logging
import ssl
from collections.abc import Callable, Iterator

import httpx
import pytest

from app.core.config import HttpClientSettings
from app.core.http_client import (
    AsyncHttpClient,
    ExternalServiceError,
    ExternalServiceTimeoutError,
    ExternalServiceUnavailableError,
    HttpClient,
    _tls_verification,
)
from app.core.logging_config import request_id_ctx

SETTINGS = HttpClientSettings(  # type: ignore[call-arg]
    _env_file=None,
    max_retries=2,
    backoff_seconds=0.5,
    backoff_max_seconds=4,
    trust_env=False,
    user_agent="template-tests",
)
BASE_URL = "https://api.acme.com"

Reply = httpx.Response | Exception


def _scripted(replies: list[Reply]) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    """Transport that answers with `replies` in order (raising exceptions)."""
    seen: list[httpx.Request] = []
    pending: Iterator[Reply] = iter(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        reply = next(pending)
        if isinstance(reply, Exception):
            raise reply
        return reply

    return httpx.MockTransport(handler), seen


def _client(transport: httpx.MockTransport, sleeps: list[float]) -> HttpClient:
    return HttpClient(
        "acme", base_url=BASE_URL, settings=SETTINGS, transport=transport, sleep=sleeps.append
    )


def _call(
    replies: list[Reply], action: Callable[[HttpClient], httpx.Response]
) -> tuple[httpx.Response, list[httpx.Request], list[float]]:
    transport, seen = _scripted(replies)
    sleeps: list[float] = []
    with _client(transport, sleeps) as client:
        return action(client), seen, sleeps


def test_sends_base_url_user_agent_and_request_id() -> None:
    token = request_id_ctx.set("req-42")
    try:
        response, seen, _ = _call(
            [httpx.Response(200, json={"id": 7})],
            lambda c: c.get("/v1/items/7", headers={"Authorization": "Bearer k"}),
        )
    finally:
        request_id_ctx.reset(token)

    assert response.json() == {"id": 7}
    (request,) = seen
    assert str(request.url) == "https://api.acme.com/v1/items/7"
    assert request.headers["User-Agent"] == "template-tests"
    assert request.headers["X-Request-ID"] == "req-42"
    assert request.headers["Authorization"] == "Bearer k"


def test_get_retries_server_errors_then_succeeds() -> None:
    response, seen, sleeps = _call(
        [httpx.Response(503), httpx.Response(502), httpx.Response(200)],
        lambda c: c.get("/v1/items"),
    )

    assert response.status_code == 200
    assert len(seen) == 3
    assert len(sleeps) == 2
    assert 0.25 <= sleeps[0] <= 0.5  # half of backoff + jitter up to the full backoff
    assert 0.5 <= sleeps[1] <= 1.0


def test_get_retries_read_timeout() -> None:
    response, seen, _ = _call(
        [httpx.ReadTimeout("slow"), httpx.Response(200)], lambda c: c.get("/v1/items")
    )

    assert response.status_code == 200
    assert len(seen) == 2


def test_gives_up_after_max_retries() -> None:
    transport, seen = _scripted([httpx.Response(503)] * 3)
    sleeps: list[float] = []

    with (
        _client(transport, sleeps) as client,
        pytest.raises(ExternalServiceUnavailableError) as exc_info,
    ):
        client.get("/v1/items")

    assert len(seen) == 3  # first attempt + HTTP_CLIENT_MAX_RETRIES
    assert exc_info.value.upstream_status == 503
    assert exc_info.value.status_code == 502
    assert exc_info.value.code == "upstream_unavailable"


def test_post_is_not_retried_after_server_error() -> None:
    transport, seen = _scripted([httpx.Response(503)])

    with _client(transport, []) as client, pytest.raises(ExternalServiceUnavailableError):
        client.post("/v1/orders", json={"sku": "A1"})

    assert len(seen) == 1


def test_post_is_not_retried_after_read_timeout() -> None:
    # The server may already have processed it; a retry could create a second order.
    transport, seen = _scripted([httpx.ReadTimeout("slow")])

    with _client(transport, []) as client, pytest.raises(ExternalServiceTimeoutError) as exc_info:
        client.post("/v1/orders", json={"sku": "A1"})

    assert len(seen) == 1
    assert exc_info.value.status_code == 504
    assert exc_info.value.code == "upstream_timeout"


def test_post_is_retried_when_the_request_never_left() -> None:
    response, seen, _ = _call(
        [httpx.ConnectError("refused"), httpx.Response(201)],
        lambda c: c.post("/v1/orders", json={"sku": "A1"}),
    )

    assert response.status_code == 201
    assert len(seen) == 2
    assert seen[1].content == b'{"sku":"A1"}'


def test_post_honours_retry_after_on_429() -> None:
    response, _, sleeps = _call(
        [httpx.Response(429, headers={"Retry-After": "3"}), httpx.Response(201)],
        lambda c: c.post("/v1/orders"),
    )

    assert response.status_code == 201
    assert sleeps == [3.0]


def test_retry_after_is_capped() -> None:
    _, _, sleeps = _call(
        [httpx.Response(429, headers={"Retry-After": "3600"}), httpx.Response(200)],
        lambda c: c.get("/v1/items"),
    )

    assert sleeps == [4.0]  # backoff_max_seconds


def test_idempotent_flag_allows_post_retries() -> None:
    response, seen, _ = _call(
        [httpx.Response(503), httpx.Response(201)],
        lambda c: c.post("/v1/orders", idempotent=True, headers={"Idempotency-Key": "k1"}),
    )

    assert response.status_code == 201
    assert len(seen) == 2


def test_client_error_is_raised_without_retry() -> None:
    transport, seen = _scripted([httpx.Response(404, json={"detail": "no such item"})])

    with _client(transport, []) as client, pytest.raises(ExternalServiceError) as exc_info:
        client.get("/v1/items/9")

    error = exc_info.value
    assert len(seen) == 1
    assert type(error) is ExternalServiceError
    assert (error.status_code, error.code, error.upstream_status) == (502, "upstream_error", 404)
    assert error.service == "acme"
    assert error.response is not None
    assert error.response.json() == {"detail": "no such item"}


def test_raise_for_status_false_returns_the_response() -> None:
    response, _, _ = _call(
        [httpx.Response(404)], lambda c: c.get("/v1/items/9", raise_for_status=False)
    )

    assert response.status_code == 404


def test_connection_failure_becomes_unavailable() -> None:
    transport, seen = _scripted([httpx.ConnectError("dns")] * 3)

    with _client(transport, []) as client, pytest.raises(ExternalServiceUnavailableError) as exc:
        client.get("/v1/items")

    assert len(seen) == 3
    assert exc.value.upstream_status is None
    assert isinstance(exc.value.__cause__, httpx.ConnectError)


def test_logs_never_include_query_string(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.http"):
        _call(
            [httpx.Response(200)],
            lambda c: c.get("/v1/search", params={"api_key": "s3cret", "q": "a@b.com"}),
        )

    (record,) = caplog.records
    duration: float = record.duration_ms  # type: ignore[attr-defined]
    assert (
        record.getMessage() == f"acme GET api.acme.com/v1/search 200 ({duration:.0f} ms, 1 attempt)"
    )
    assert "s3cret" not in caplog.text
    assert "a@b.com" not in caplog.text
    assert record.url == "api.acme.com/v1/search"  # type: ignore[attr-defined]
    assert record.upstream == "acme"  # type: ignore[attr-defined]


def test_retries_are_logged_as_warnings(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.http"):
        _call([httpx.Response(503), httpx.Response(200)], lambda c: c.get("/v1/items"))

    assert [r.levelname for r in caplog.records] == ["WARNING", "INFO"]
    assert "retrying" in caplog.records[0].getMessage()


async def test_async_client_retries_and_raises() -> None:
    calls: list[httpx.Request] = []
    sleeps: list[float] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500 if len(calls) == 1 else 404)

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async with AsyncHttpClient(
        "acme",
        base_url=BASE_URL,
        settings=SETTINGS,
        transport=httpx.MockTransport(handler),
        sleep=fake_sleep,
    ) as client:
        with pytest.raises(ExternalServiceError) as exc_info:
            await client.get("/v1/items/1")

    assert len(calls) == 2
    assert len(sleeps) == 1
    assert exc_info.value.upstream_status == 404


async def test_async_client_returns_response() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"ok": True}))

    async with AsyncHttpClient(
        "acme", base_url=BASE_URL, settings=SETTINGS, transport=transport
    ) as client:
        response = await client.post("/v1/orders", json={})

    assert response.json() == {"ok": True}


def test_certificate_failure_is_not_retried() -> None:
    cause = ssl.SSLCertVerificationError("certificate verify failed")
    error = httpx.ConnectError("tls")
    error.__cause__ = cause
    transport, seen = _scripted([error, httpx.Response(200)])

    with _client(transport, []) as client, pytest.raises(ExternalServiceUnavailableError):
        client.get("/v1/items")

    assert len(seen) == 1


def test_strict_x509_is_the_default() -> None:
    assert _tls_verification(SETTINGS) is True


def test_x509_strict_can_be_relaxed_but_still_verifies() -> None:
    relaxed = SETTINGS.model_copy(update={"x509_strict": False})

    context = _tls_verification(relaxed)

    assert isinstance(context, ssl.SSLContext)
    assert not context.verify_flags & ssl.VERIFY_X509_STRICT
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


# ── Streaming ───────────────────────────────────────────────────────────


def _async_client(handler: Callable[[httpx.Request], httpx.Response]) -> AsyncHttpClient:
    return AsyncHttpClient(
        "acme", base_url=BASE_URL, settings=SETTINGS, transport=httpx.MockTransport(handler)
    )


async def test_stream_yields_response_lines() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"data: 1\n\ndata: 2\n\n")

    token = request_id_ctx.set("req-stream")
    try:
        async with (
            _async_client(handler) as client,
            client.stream("post", "/v1/events", json={}) as response,
        ):
            lines = [line async for line in response.aiter_lines() if line]
    finally:
        request_id_ctx.reset(token)

    assert lines == ["data: 1", "data: 2"]
    assert seen[0].method == "POST"
    assert seen[0].headers["X-Request-ID"] == "req-stream"


async def test_stream_error_status_raises_and_is_not_retried() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(503)

    async with _async_client(handler) as client:
        with pytest.raises(ExternalServiceUnavailableError) as info:
            async with client.stream("GET", "/v1/events"):
                pass
    assert info.value.upstream_status == 503
    assert len(calls) == 1


async def test_stream_connection_error_is_mapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with _async_client(handler) as client:
        with pytest.raises(ExternalServiceUnavailableError):
            async with client.stream("GET", "/v1/events"):
                pass


async def test_stream_error_while_reading_is_mapped() -> None:
    async with _async_client(lambda _: httpx.Response(200, content=b"x")) as client:
        with pytest.raises(ExternalServiceTimeoutError):
            async with client.stream("GET", "/v1/events"):
                raise httpx.ReadTimeout("slow")
