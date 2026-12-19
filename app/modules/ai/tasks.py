"""AI jobs (queue: ai). For slow or bulk generation, so no user waits on it:

    from app.modules.ai.tasks import generate_task
    generate_task.delay(request.model_dump(mode="json"), feature="summaries")

The return value (an LLMResponse as JSON) stays in the result backend for
CELERY_RESULT_EXPIRES_SECONDS. For real features, write your own task that
calls `create_llm()` and saves what you need to the database.
"""

import logging
from typing import Any

from app.core.ai.client import create_llm
from app.core.ai.types import LLMRequest, LLMResponse
from app.core.http_client import ExternalServiceUnavailableError
from app.worker.celery_app import celery_app
from app.worker.runner import run_async

logger = logging.getLogger(__name__)


async def _generate(request: LLMRequest, feature: str, user_id: str | None) -> LLMResponse:
    # A new client per task: each task runs in its own event loop.
    async with create_llm() as llm:
        return await llm.generate(request, feature=feature, user_id=user_id)


@celery_app.task(
    name="ai.generate",
    # Provider down, overloaded (429/5xx) or timing out: try again later.
    autoretry_for=(ExternalServiceUnavailableError,),
    retry_backoff=30,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=3,
)
def generate_task(
    request: dict[str, Any], feature: str = "task", user_id: str | None = None
) -> dict[str, Any]:
    response = run_async(_generate(LLMRequest.model_validate(request), feature, user_id))
    return response.model_dump(mode="json")
