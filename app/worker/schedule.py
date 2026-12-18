"""Periodic jobs. Beat only publishes them; a worker runs them.

Run exactly one beat process per environment, or every job runs twice.
Times are UTC.
"""

from typing import Any

from celery.schedules import crontab

BEAT_SCHEDULE: dict[str, dict[str, Any]] = {
    "purge-expired-refresh-tokens": {
        "task": "auth.purge_expired_refresh_tokens",
        "schedule": crontab(minute="0"),  # hourly
    },
    "report-stats": {
        "task": "system.report_stats",
        "schedule": crontab(minute="*/15"),
    },
}
