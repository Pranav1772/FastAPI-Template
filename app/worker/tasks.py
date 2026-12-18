"""System tasks."""

import logging

import httpx

from app.core.internal_client import InternalApiClient
from app.core.logging_config import request_id_ctx
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="system.ping")
def ping() -> dict[str, str]:
    """Round-trip check: `ping.delay().get(timeout=5)`. Returns the request id
    the worker saw, so it also verifies request-id propagation."""
    logger.info("pong")
    return {"status": "pong", "request_id": request_id_ctx.get() or "-"}


@celery_app.task(
    name="system.report_stats",
    autoretry_for=(httpx.TransportError,),
    retry_backoff=True,
    max_retries=3,
)
def report_stats() -> dict[str, int]:
    """Scheduled by beat. Demonstrates worker -> api over the internal network:
    fetches /internal/stats with a service token and logs it."""
    with InternalApiClient.from_settings() as api:
        stats: dict[str, int] = api.get("/internal/stats")
    logger.info("Usage stats", extra=stats)
    return stats
