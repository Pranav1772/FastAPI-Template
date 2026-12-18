from typing import Annotated

from fastapi import Depends

from app.modules.notifications.service import NotificationService


def get_notification_service() -> NotificationService:
    return NotificationService()


NotificationServiceDep = Annotated[NotificationService, Depends(get_notification_service)]
