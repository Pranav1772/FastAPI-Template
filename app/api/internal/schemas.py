from pydantic import BaseModel


class PingRead(BaseModel):
    status: str
    caller: str


class StatsRead(BaseModel):
    users_total: int
    users_active: int
    refresh_tokens_active: int
