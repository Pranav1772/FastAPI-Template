"""HTTP client for the internal API, used by the worker (sync, like Celery tasks).

    with InternalApiClient.from_settings() as api:
        stats = api.get("/internal/stats")

Every call carries a fresh service token and the current request id, so the
API's log lines for the call share the id of whatever triggered the job.
"""

from types import TracebackType
from typing import Any, Self

import httpx

from app.core.config import InternalSettings, get_settings
from app.core.internal_auth import create_service_token
from app.core.logging_config import request_id_ctx
from app.core.middleware import REQUEST_ID_HEADER


class InternalApiError(Exception):
    """The internal API answered with an error status."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(f"{status_code} {code}: {message}")
        self.status_code = status_code
        self.code = code


class InternalApiClient:
    def __init__(
        self,
        settings: InternalSettings,
        service_name: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.service_name = service_name
        self._http = httpx.Client(
            base_url=settings.api_url,
            timeout=settings.timeout_seconds,
            transport=transport,
            # Never send internal traffic through HTTP(S)_PROXY (e.g. a corporate proxy).
            trust_env=False,
        )

    @classmethod
    def from_settings(cls) -> Self:
        settings = get_settings()
        return cls(settings.internal, settings.app.service_name)

    def request(self, method: str, path: str, *, json: Any = None) -> Any:
        headers = {
            "Authorization": f"Bearer {create_service_token(self.service_name, self.settings)}"
        }
        if request_id := request_id_ctx.get():
            headers[REQUEST_ID_HEADER] = request_id
        response = self._http.request(method, path, json=json, headers=headers)
        if response.is_error:
            raise _to_error(response)
        return response.json() if response.content else None

    def get(self, path: str) -> Any:
        return self.request("GET", path)

    def post(self, path: str, json: Any = None) -> Any:
        return self.request("POST", path, json=json)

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


def _to_error(response: httpx.Response) -> InternalApiError:
    try:
        error = response.json()["error"]
        return InternalApiError(response.status_code, str(error["code"]), str(error["message"]))
    except (ValueError, KeyError, TypeError):
        return InternalApiError(response.status_code, "unexpected_response", response.text[:200])
