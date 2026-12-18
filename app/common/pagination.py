"""Offset pagination shared by every list endpoint."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query
from pydantic import BaseModel

MAX_PAGE_SIZE = 100


@dataclass(frozen=True)
class PaginationParams:
    offset: int
    limit: int


def get_pagination(
    offset: Annotated[int, Query(ge=0, description="Number of items to skip.")] = 0,
    limit: Annotated[
        int, Query(ge=1, le=MAX_PAGE_SIZE, description="Maximum number of items to return.")
    ] = 20,
) -> PaginationParams:
    return PaginationParams(offset=offset, limit=limit)


Pagination = Annotated[PaginationParams, Depends(get_pagination)]


class Page[T](BaseModel):
    items: list[T]
    total: int
    offset: int
    limit: int
