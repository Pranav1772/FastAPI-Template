"""Internal endpoints. Every route here requires a service token (router-level
dependency), so a new route cannot be added unprotected by accident."""

import uuid

from fastapi import APIRouter, Depends

from app.api.deps import DbSession
from app.api.internal.dependencies import ServiceCaller, get_service_caller
from app.api.internal.schemas import PingRead, StatsRead
from app.api.internal.service import StatsService
from app.modules.users.dependencies import UserServiceDep
from app.modules.users.schemas import UserRead

router = APIRouter(
    prefix="/internal",
    tags=["internal"],
    include_in_schema=False,
    dependencies=[Depends(get_service_caller)],
)


@router.get("/ping")
async def ping(caller: ServiceCaller) -> PingRead:
    """Checks connectivity and credentials; echoes who called."""
    return PingRead(status="ok", caller=caller.service)


@router.get("/stats")
async def stats(db: DbSession) -> StatsRead:
    return await StatsService(db).get_stats()


@router.get("/users/{user_id}")
async def get_user(user_id: uuid.UUID, users: UserServiceDep) -> UserRead:
    return UserRead.model_validate(await users.get_user(user_id))
