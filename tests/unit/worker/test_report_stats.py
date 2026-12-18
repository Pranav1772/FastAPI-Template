from unittest.mock import MagicMock, patch

from app.worker.tasks import report_stats


def test_report_stats_fetches_internal_stats() -> None:
    stats = {"users_total": 3, "users_active": 2, "refresh_tokens_active": 1}
    api = MagicMock()
    api.__enter__.return_value.get.return_value = stats

    with patch("app.worker.tasks.InternalApiClient.from_settings", return_value=api):
        assert report_stats.apply().get() == stats

    api.__enter__.return_value.get.assert_called_once_with("/internal/stats")
