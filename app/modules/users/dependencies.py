from typing import Annotated

from fastapi import Depends

from app.api.deps import DbSession
from app.modules.notifications.dependencies import NotificationServiceDep
from app.modules.users.service import UserService


def get_user_service(db: DbSession, notifications: NotificationServiceDep) -> UserService:
    return UserService(db, notifications=notifications)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]
