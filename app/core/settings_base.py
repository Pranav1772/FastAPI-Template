"""Shared base class for every settings group.

Each group (app, db, log, email, ...) subclasses `EnvSettings` and sets its own
`env_prefix`, e.g. `SettingsConfigDict(env_prefix="DB_")`. Pydantic merges the
subclass config with this one, so all groups read the same `.env` file.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )
