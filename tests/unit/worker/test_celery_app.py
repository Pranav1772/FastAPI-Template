import pytest

from app.core.config import CelerySettings
from app.worker.celery_app import celery_app, create_celery_app
from app.worker.queues import TaskQueue
from app.worker.schedule import BEAT_SCHEDULE

celery_app.loader.import_default_modules()


def _queue_for(task_name: str) -> str:
    return str(celery_app.amqp.router.route({}, task_name)["queue"].name)


def test_tasks_are_registered() -> None:
    assert {
        "system.ping",
        "auth.purge_expired_refresh_tokens",
        "notifications.send_email",
        "ai.generate",
    } <= set(celery_app.tasks)


def test_routing() -> None:
    assert _queue_for("system.ping") == TaskQueue.DEFAULT
    assert _queue_for("auth.purge_expired_refresh_tokens") == TaskQueue.MAINTENANCE
    assert _queue_for("notifications.send_email") == TaskQueue.EMAILS
    assert _queue_for("ai.generate") == TaskQueue.AI


def test_every_scheduled_job_points_at_a_registered_task() -> None:
    assert BEAT_SCHEDULE
    for entry in BEAT_SCHEDULE.values():
        assert entry["task"] in celery_app.tasks


def test_settings_are_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    # Celery itself prefers the CELERY_BROKER_URL env var over the config value.
    monkeypatch.delenv("CELERY_BROKER_URL", raising=False)
    app = create_celery_app(
        CelerySettings(broker_url="redis://broker:6379/5", task_time_limit_seconds=42)
    )
    assert app.conf.broker_url == "redis://broker:6379/5"
    assert app.conf.task_time_limit == 42
    assert app.conf.task_acks_late is True
    assert app.conf.accept_content == ["json"]
