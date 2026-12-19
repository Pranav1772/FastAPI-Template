"""HTTP clients for third-party APIs (payments, SMS, maps, ...).

    # API code (async)
    async with AsyncHttpClient("acme", base_url="https://api.acme.com") as acme:
        item = (await acme.get("/v1/items/42")).json()

    # Celery tasks (sync)
    with HttpClient("acme", base_url="https://api.acme.com") as acme:
        acme.post("/v1/orders", json=payload)

Every call gets:
  * Timeouts: HTTP_CLIENT_TIMEOUT_SECONDS overall, HTTP_CLIENT_CONNECT_TIMEOUT_SECONDS
    to connect.
  * Retries with exponential backoff and jitter (HTTP_CLIENT_MAX_RETRIES), only
    where a retry cannot do the work twice:
      - GET, HEAD, OPTIONS, PUT, DELETE: connection errors, timeouts,
        429, 500, 502, 503, 504.
      - POST, PATCH: only when the request never reached the server (connect
        error or timeout) or the server answered 429. Pass `idempotent=True`
        for a POST the provider deduplicates (e.g. with an Idempotency-Key).
    `Retry-After` (in seconds) is honoured, up to HTTP_CLIENT_BACKOFF_MAX_SECONDS.
  * A log line per call (plus one per retry): service, method, host + path,
    status, duration, attempts.
    Query strings, headers and bodies are never logged; they often hold keys
    or personal data.
  * The current X-Request-ID, so a provider's support team can find the call.
  * Errors as AppError subclasses. Raised inside a request they become the
    standard error envelope (502 or 504); Celery tasks can autoretry on
    `ExternalServiceUnavailableError`.

`AsyncHttpClient.stream()` reads a reply as it arrives (server-sent events,
large downloads). It is never retried: part of the reply may already be used.

Reuse one client per provider where you can: each client keeps its own
connection pool, and a new one pays for a fresh TLS handshake.

Not for calls between our own containers; use InternalApiClient for those.
"""

import asyncio
import logging
import random
import ssl
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from types import TracebackType
from typing import Any, Self

import httpx
from fastapi import status

from app.core.config import HttpClientSettings, get_settings
from app.core.exceptions import AppError
from app.core.logging_config import request_id_ctx
from app.core.middleware import REQUEST_ID_HEADER

logger = logging.getLogger("app.http")

IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
# Raised before any byte of the request reached the server: always safe to retry.
_NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


class ExternalServiceError(AppError):
    """A third-party API answered with an error status (after any retries).

    `upstream_status` and `response` let integration code inspect the reply;
    API clients only see a generic 502, never the provider's error body."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "upstream_error"
    message = "A service we depend on returned an error."

    def __init__(
        self,
        service: str,
        message: str | None = None,
        *,
        upstream_status: int | None = None,
        response: httpx.Response | None = None,
    ) -> None:
        super().__init__(message)
        self.service = service
        self.upstream_status = upstream_status
        self.response = response


class ExternalServiceUnavailableError(ExternalServiceError):
    """Connection failed, or the service kept answering 429/5xx. Worth retrying later."""

    code = "upstream_unavailable"
    message = "A service we depend on is unavailable. Try again later."


class ExternalServiceTimeoutError(ExternalServiceUnavailableError):
    status_code = status.HTTP_504_GATEWAY_TIMEOUT
    code = "upstream_timeout"
    message = "A service we depend on did not respond in time."


def _tls_verification(settings: HttpClientSettings) -> bool | ssl.SSLContext:
    if settings.x509_strict:
        return True
    # Python 3.13+ also rejects certificates that break some RFC 5280 rules,
    # which TLS-inspecting proxies often issue. Chain and hostname are still checked.
    context = ssl.create_default_context()
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return context


def _is_certificate_error(exc: BaseException) -> bool:
    """A failed certificate check won't pass on a retry."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, ssl.SSLCertVerificationError):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False


class _BaseClient:
    def __init__(self, service: str, settings: HttpClientSettings | None) -> None:
        self.service = service
        self.settings = settings or get_settings().http

    def _client_options(
        self,
        base_url: str,
        headers: Mapping[str, str] | None,
        auth: httpx.Auth | None,
        timeout: float | None,
    ) -> dict[str, Any]:
        return {
            "base_url": base_url,
            "headers": {"User-Agent": self.settings.user_agent, **(headers or {})},
            "auth": auth,
            "timeout": httpx.Timeout(
                timeout or self.settings.timeout_seconds,
                connect=self.settings.connect_timeout_seconds,
            ),
            "trust_env": self.settings.trust_env,
            "verify": _tls_verification(self.settings),
        }

    @staticmethod
    def _call_headers(headers: Mapping[str, str] | None) -> dict[str, str]:
        merged = dict(headers or {})
        if request_id := request_id_ctx.get():
            merged.setdefault(REQUEST_ID_HEADER, request_id)
        return merged

    def _backoff(self, attempt: int) -> float:
        ceiling = min(
            self.settings.backoff_max_seconds, self.settings.backoff_seconds * 2 ** (attempt - 1)
        )
        return ceiling / 2 + random.uniform(0, ceiling / 2)

    def _delay_after_error(
        self, exc: httpx.TransportError, attempt: int, idempotent: bool
    ) -> float | None:
        """Seconds to wait before retrying, or None to give up."""
        if attempt > self.settings.max_retries or _is_certificate_error(exc):
            return None
        if isinstance(exc, _NOT_SENT_ERRORS) or idempotent:
            return self._backoff(attempt)
        return None

    def _delay_after_response(
        self, response: httpx.Response, attempt: int, idempotent: bool
    ) -> float | None:
        if attempt > self.settings.max_retries:
            return None
        if response.status_code not in RETRYABLE_STATUSES:
            return None
        if response.status_code != 429 and not idempotent:
            return None
        retry_after = response.headers.get("Retry-After", "")
        if retry_after.isdigit():
            return min(float(retry_after), self.settings.backoff_max_seconds)
        return self._backoff(attempt)

    def _error_for_exception(self, exc: httpx.TransportError) -> ExternalServiceError:
        if isinstance(exc, httpx.TimeoutException):
            return ExternalServiceTimeoutError(self.service)
        return ExternalServiceUnavailableError(self.service)

    def _error_for_response(self, response: httpx.Response) -> ExternalServiceError:
        error_type = (
            ExternalServiceUnavailableError
            if response.status_code in RETRYABLE_STATUSES
            else ExternalServiceError
        )
        return error_type(self.service, upstream_status=response.status_code, response=response)

    def _log(
        self,
        request: httpx.Request,
        started: float,
        attempts: int,
        *,
        response: httpx.Response | None = None,
        error: Exception | None = None,
        retry_in: float | None = None,
    ) -> None:
        target = f"{request.url.host}{request.url.path}"
        outcome = str(response.status_code) if response is not None else type(error).__name__
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        extra = {
            "upstream": self.service,
            "method": request.method,
            "url": target,
            "status_code": response.status_code if response is not None else None,
            "error": type(error).__name__ if error is not None else None,
            "duration_ms": duration_ms,
            "attempt": attempts,
        }
        if retry_in is not None:
            logger.warning(
                "%s %s %s %s, retrying in %.1fs (attempt %d)",
                self.service,
                request.method,
                target,
                outcome,
                retry_in,
                attempts,
                extra=extra,
            )
            return
        failed = error is not None or (response is not None and response.is_error)
        logger.log(
            logging.WARNING if failed else logging.INFO,
            "%s %s %s %s (%.0f ms, %d attempt%s)",
            self.service,
            request.method,
            target,
            outcome,
            duration_ms,
            attempts,
            "" if attempts == 1 else "s",
            extra=extra,
        )


class HttpClient(_BaseClient):
    """Sync client, for Celery tasks and the CLI."""

    def __init__(
        self,
        service: str,
        *,
        base_url: str = "",
        headers: Mapping[str, str] | None = None,
        auth: httpx.Auth | None = None,
        timeout: float | None = None,
        settings: HttpClientSettings | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(service, settings)
        self._sleep = sleep
        self._http = httpx.Client(
            transport=transport, **self._client_options(base_url, headers, auth, timeout)
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        idempotent: bool | None = None,
        raise_for_status: bool = True,
        headers: Mapping[str, str] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """Send a request, retrying where safe. Extra kwargs go to httpx
        (`params`, `json`, `data`, `content`, `files`, ...)."""
        method = method.upper()
        safe_to_repeat = method in IDEMPOTENT_METHODS if idempotent is None else idempotent
        call_headers = self._call_headers(headers)
        started = time.perf_counter()
        attempt = 0
        while True:
            attempt += 1
            request = self._http.build_request(method, url, headers=call_headers, **kwargs)
            try:
                response = self._http.send(request)
            except httpx.TransportError as exc:
                delay = self._delay_after_error(exc, attempt, safe_to_repeat)
                self._log(request, started, attempt, error=exc, retry_in=delay)
                if delay is None:
                    raise self._error_for_exception(exc) from exc
                self._sleep(delay)
                continue
            delay = self._delay_after_response(response, attempt, safe_to_repeat)
            self._log(request, started, attempt, response=response, retry_in=delay)
            if delay is not None:
                response.close()
                self._sleep(delay)
                continue
            if raise_for_status and response.is_error:
                raise self._error_for_response(response)
            return response

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("PUT", url, **kwargs)

    def patch(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("PATCH", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("DELETE", url, **kwargs)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()


class AsyncHttpClient(_BaseClient):
    """Async client, for API code."""

    def __init__(
        self,
        service: str,
        *,
        base_url: str = "",
        headers: Mapping[str, str] | None = None,
        auth: httpx.Auth | None = None,
        timeout: float | None = None,
        settings: HttpClientSettings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        super().__init__(service, settings)
        self._sleep = sleep
        self._http = httpx.AsyncClient(
            transport=transport, **self._client_options(base_url, headers, auth, timeout)
        )

    async def request(
        self,
        method: str,
        url: str,
        *,
        idempotent: bool | None = None,
        raise_for_status: bool = True,
        headers: Mapping[str, str] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """Send a request, retrying where safe. Extra kwargs go to httpx
        (`params`, `json`, `data`, `content`, `files`, ...)."""
        method = method.upper()
        safe_to_repeat = method in IDEMPOTENT_METHODS if idempotent is None else idempotent
        call_headers = self._call_headers(headers)
        started = time.perf_counter()
        attempt = 0
        while True:
            attempt += 1
            request = self._http.build_request(method, url, headers=call_headers, **kwargs)
            try:
                response = await self._http.send(request)
            except httpx.TransportError as exc:
                delay = self._delay_after_error(exc, attempt, safe_to_repeat)
                self._log(request, started, attempt, error=exc, retry_in=delay)
                if delay is None:
                    raise self._error_for_exception(exc) from exc
                await self._sleep(delay)
                continue
            delay = self._delay_after_response(response, attempt, safe_to_repeat)
            self._log(request, started, attempt, response=response, retry_in=delay)
            if delay is not None:
                await response.aclose()
                await self._sleep(delay)
                continue
            if raise_for_status and response.is_error:
                raise self._error_for_response(response)
            return response

    @asynccontextmanager
    async def stream(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[httpx.Response]:
        """Send a request and yield the response before its body is read:

            async with client.stream("POST", "/v1/chat", json=body) as response:
                async for line in response.aiter_lines():
                    ...

        Error statuses raise like `request()`; so do connection errors and
        timeouts while reading. The logged duration is the time to the headers."""
        request = self._http.build_request(
            method.upper(), url, headers=self._call_headers(headers), **kwargs
        )
        started = time.perf_counter()
        try:
            response = await self._http.send(request, stream=True)
        except httpx.TransportError as exc:
            self._log(request, started, 1, error=exc)
            raise self._error_for_exception(exc) from exc
        try:
            self._log(request, started, 1, response=response)
            if response.is_error:
                await response.aread()
                raise self._error_for_response(response)
            try:
                yield response
            except httpx.TransportError as exc:
                raise self._error_for_exception(exc) from exc
        finally:
            await response.aclose()

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("POST", url, **kwargs)

    async def put(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("PUT", url, **kwargs)

    async def patch(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("PATCH", url, **kwargs)

    async def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("DELETE", url, **kwargs)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()
