"""Queue names and routing.

Task names follow `<module>.<action>` (e.g. `auth.purge_expired_refresh_tokens`).
Anything not routed here goes to the default queue.
"""

from enum import StrEnum

from kombu import Queue


class TaskQueue(StrEnum):
    DEFAULT = "default"
    # Housekeeping that must never delay user-facing jobs.
    MAINTENANCE = "maintenance"
    # Outgoing mail; slow SMTP servers must not block other jobs.
    EMAILS = "emails"
    # AI generation: slow, and limited by the provider's rate limits.
    AI = "ai"


TASK_QUEUES = tuple(Queue(queue.value, routing_key=queue.value) for queue in TaskQueue)

TASK_ROUTES: dict[str, dict[str, str]] = {
    "auth.purge_*": {"queue": TaskQueue.MAINTENANCE.value},
    "notifications.*": {"queue": TaskQueue.EMAILS.value},
    "ai.*": {"queue": TaskQueue.AI.value},
}
