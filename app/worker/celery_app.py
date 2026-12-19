"""The Celery application.

    worker:  celery -A app.worker.celery_app worker -Q default,maintenance,emails,ai
    beat:    celery -A app.worker.celery_app beat

To add tasks to a module, create `app/modules/<name>/tasks.py` and list it in
TASK_MODULES.
"""

from celery import Celery

import app.db.models  # registers every ORM model before tasks query
import app.worker.signals  # noqa: F401  (connects logging + request-id handlers)
from app.core.config import CelerySettings, get_settings
from app.worker.queues import TASK_QUEUES, TASK_ROUTES, TaskQueue
from app.worker.schedule import BEAT_SCHEDULE

TASK_MODULES = [
    "app.worker.tasks",
    "app.modules.auth.tasks",
    "app.modules.notifications.tasks",
    "app.modules.ai.tasks",
]


def create_celery_app(settings: CelerySettings | None = None) -> Celery:
    settings = settings or get_settings().celery
    celery = Celery("app", include=TASK_MODULES)
    celery.conf.update(
        broker_url=settings.broker_url,
        result_backend=settings.result_backend,
        result_expires=settings.result_expires_seconds,
        broker_connection_retry_on_startup=True,
        # With acks_late a job unacked for this long is redelivered: keep it
        # above the longest task runtime and any countdown/ETA you use.
        broker_transport_options={"visibility_timeout": 3600},
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_queues=TASK_QUEUES,
        task_default_queue=TaskQueue.DEFAULT.value,
        task_routes=TASK_ROUTES,
        # Ack after the task finishes, so a crashed worker's job is retried.
        # Tasks must therefore be idempotent.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_time_limit=settings.task_time_limit_seconds,
        task_soft_time_limit=settings.task_soft_time_limit_seconds,
        task_track_started=True,
        worker_hijack_root_logger=False,
        beat_schedule=BEAT_SCHEDULE,
    )
    return celery


celery_app = create_celery_app()
