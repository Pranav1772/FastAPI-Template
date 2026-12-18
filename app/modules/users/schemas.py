"""Request/response schemas. Naming: <Entity>Create / <Entity>Update / <Entity>Read."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field

NormalizedEmail = Annotated[EmailStr, AfterValidator(str.lower)]
Password = Annotated[str, Field(min_length=8, max_length=128)]
FullName = Annotated[str, Field(min_length=1, max_length=255)]


class UserCreate(BaseModel):
    email: NormalizedEmail
    password: Password
    full_name: FullName | None = None


class UserUpdate(BaseModel):
    """Admin partial update: only fields present in the request body change."""

    email: NormalizedEmail | None = None
    password: Password | None = None
    full_name: FullName | None = None
    is_active: bool | None = None
    is_superuser: bool | None = None


class UserSelfUpdate(BaseModel):
    """A user updating their own profile. Changing the password requires the
    current one, and signs out every other session."""

    email: NormalizedEmail | None = None
    full_name: FullName | None = None
    password: Password | None = None
    current_password: str | None = Field(default=None, max_length=128)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str | None
    is_active: bool
    is_superuser: bool
    created_at: datetime
    updated_at: datetime
