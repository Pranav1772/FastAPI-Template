"""Celery signal handlers: logging setup and request-id propagation.

Celery's "Task ... succeeded" line normally includes the task's return value,
which can hold personal data or AI replies; it is logged as "<not logged>".

Publishing side (api): the current request id is copied into the message
headers. Worker side: it is put back into `request_id_ctx` for the task's
duration, so every log line from the task carries the id of the request that
enqueued it. Tasks published without one (e.g. by beat) use their task id.
"""

import logging
from contextvars import Token
from typing import Any

from celery import Task, signals

from app.core.config import get_settings
from app.core.logging_config import request_id_ctx, setup_logging

REQUEST_ID_HEADER = "request_id"

_context_tokens: dict[str, Token[str | None]] = {}


class HideTaskResultFilter(logging.Filter):
    """Hides the return value in Celery's task-succeeded log line."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, dict) and "return_value" in args:
            record.args = {**args, "return_value": "<not logged>"}
        return True


TASK_TRACE_LOGGER = "celery.app.trace"


@signals.setup_logging.connect
def configure_logging(**_: Any) -> None:
    """Use our logging config instead of Celery's (connecting this disables Celery's)."""
    settings = get_settings()
    setup_logging(settings.log, service_name=settings.app.service_name)
    trace_logger = logging.getLogger(TASK_TRACE_LOGGER)
    if not any(isinstance(f, HideTaskResultFilter) for f in trace_logger.filters):
        trace_logger.addFilter(HideTaskResultFilter())


@signals.before_task_publish.connect
def attach_request_id(headers: dict[str, Any] | None = None, **_: Any) -> None:
    request_id = request_id_ctx.get()
    if headers is not None and request_id and REQUEST_ID_HEADER not in headers:
        headers[REQUEST_ID_HEADER] = request_id


def _incoming_request_id(task: Task[Any, Any]) -> str | None:
    request = task.request
    value = getattr(request, REQUEST_ID_HEADER, None)
    if value is None:
        # Some Celery versions nest custom headers under `request.headers`.
        value = (getattr(request, "headers", None) or {}).get(REQUEST_ID_HEADER)
    return str(value) if value else None


@signals.task_prerun.connect
def bind_request_id(task_id: str, task: Task[Any, Any], **_: Any) -> None:
    _context_tokens[task_id] = request_id_ctx.set(_incoming_request_id(task) or task_id)


@signals.task_postrun.connect
def unbind_request_id(task_id: str, **_: Any) -> None:
    token = _context_tokens.pop(task_id, None)
    if token is not None:
        request_id_ctx.reset(token)
