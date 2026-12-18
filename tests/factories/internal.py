from datetime import datetime

from app.core.config import get_settings
from app.core.internal_auth import create_service_token


def service_headers(service: str = "worker", *, now: datetime | None = None) -> dict[str, str]:
    token = create_service_token(service, get_settings().internal, now=now)
    return {"Authorization": f"Bearer {token}"}
