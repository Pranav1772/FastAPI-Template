"""AI errors. Raised inside a request they become the standard error envelope.

A provider that cannot be reached, times out or answers with an error raises
the ExternalService* errors from app.core.http_client (502 / 504), like any
other third-party API.
"""

from fastapi import status

from app.core.exceptions import AppError


class AIDisabledError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "ai_disabled"
    message = "AI features are not configured on this server."


class AIInvalidOutputError(AppError):
    """The model's reply did not match the expected format, even after retries."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "ai_invalid_output"
    message = "The AI model returned an answer in an unexpected format."


class AIRateLimitError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "ai_rate_limited"
    message = "Too many AI requests. Try again shortly."

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(headers={"Retry-After": str(retry_after_seconds)})
        self.retry_after_seconds = retry_after_seconds
