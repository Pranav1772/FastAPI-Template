"""HTTP layer for users: parse input, call the service, shape the output.

/users/me      → any logged-in user (scope `me`)
/users[/{id}]  → administrators (scopes `users:read` / `users:write`)
"""

import uuid

from fastapi import APIRouter, Security, status

from app.common.pagination import Page, Pagination
from app.core.oauth2 import Scope
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.users.dependencies import UserServiceDep
from app.modules.users.schemas import UserCreate, UserRead, UserSelfUpdate, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])

can_read_users = [Security(get_current_user, scopes=[Scope.USERS_READ])]
can_write_users = [Security(get_current_user, scopes=[Scope.USERS_WRITE])]


# ── Current user (declared before /{user_id} so "me" is not parsed as an id) ──


@router.get("/me", summary="Get my profile")
async def read_me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.patch("/me", summary="Update my profile")
async def update_me(
    user: CurrentUser, payload: UserSelfUpdate, service: UserServiceDep
) -> UserRead:
    return UserRead.model_validate(await service.update_me(user, payload))


# ── Administration ──────────────────────────────────────────────────────


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create a user",
    dependencies=can_write_users,
)
async def create_user(payload: UserCreate, service: UserServiceDep) -> UserRead:
    return UserRead.model_validate(await service.create_user(payload))


@router.get("", summary="List users", dependencies=can_read_users)
async def list_users(service: UserServiceDep, pagination: Pagination) -> Page[UserRead]:
    users, total = await service.list_users(offset=pagination.offset, limit=pagination.limit)
    return Page[UserRead](
        items=[UserRead.model_validate(user) for user in users],
        total=total,
        offset=pagination.offset,
        limit=pagination.limit,
    )


@router.get("/{user_id}", summary="Get a user", dependencies=can_read_users)
async def get_user(user_id: uuid.UUID, service: UserServiceDep) -> UserRead:
    return UserRead.model_validate(await service.get_user(user_id))


@router.patch("/{user_id}", summary="Update a user", dependencies=can_write_users)
async def update_user(user_id: uuid.UUID, payload: UserUpdate, service: UserServiceDep) -> UserRead:
    return UserRead.model_validate(await service.update_user(user_id, payload))


@router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a user",
    dependencies=can_write_users,
)
async def delete_user(user_id: uuid.UUID, service: UserServiceDep) -> None:
    await service.delete_user(user_id)
