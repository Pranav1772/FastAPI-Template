"""Logging configuration shared by every process (api, worker, beat).

Call `setup_logging(settings.log, service_name="api")` once at process start.
Every record gets `service` and `request_id` fields, so one request can be
traced across the API and the background jobs it triggers.
"""

import json
import logging
import logging.config
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic_settings import SettingsConfigDict

from app.core.settings_base import EnvSettings

# Set by RequestContextMiddleware (and, later, by Celery task signals).
request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

# Attributes every LogRecord has; anything else was passed via `extra=`.
_STANDARD_ATTRS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


class LogSettings(EnvSettings):
    model_config = SettingsConfigDict(env_prefix="LOG_")

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    format: Literal["json", "console"] = "json"


class ContextFilter(logging.Filter):
    """Adds `service` and `request_id` to every record."""

    def __init__(self, service_name: str) -> None:
        super().__init__()
        self.service_name = service_name

    def filter(self, record: logging.LogRecord) -> bool:
        record.service = self.service_name
        record.request_id = request_id_ctx.get() or "-"
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line, ready for Loki / ELK / CloudWatch."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "service": getattr(record, "service", None),
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
        }
        payload.update(
            {
                key: value
                for key, value in record.__dict__.items()
                if key not in _STANDARD_ATTRS and key not in payload
            }
        )
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


CONSOLE_FORMAT = (
    "%(asctime)s | %(levelname)-8s | %(service)s | %(request_id)s | %(name)s | %(message)s"
)


def setup_logging(settings: LogSettings, service_name: str) -> None:
    formatter = {"()": JsonFormatter} if settings.format == "json" else {"format": CONSOLE_FORMAT}
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {"context": {"()": ContextFilter, "service_name": service_name}},
            "formatters": {"default": formatter},
            "handlers": {
                "stdout": {
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout",
                    "formatter": "default",
                    "filters": ["context"],
                }
            },
            "root": {"level": settings.level, "handlers": ["stdout"]},
            "loggers": {
                # Route uvicorn through our handler instead of its own.
                "uvicorn": {"handlers": [], "propagate": True},
                "uvicorn.error": {"handlers": [], "propagate": True},
                # Our middleware logs each request, so silence the duplicate.
                "uvicorn.access": {"handlers": [], "level": "WARNING", "propagate": True},
                "sqlalchemy.engine": {"level": "WARNING"},
                # httpx logs full URLs, query strings (API keys, emails) included.
                # app.core.http_client logs each call without them.
                "httpx": {"level": "WARNING"},
                "httpcore": {"level": "WARNING"},
            },
        }
    )
