from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. Every value comes from an environment variable."""

    database_url: str
    redis_url: str | None
    iam_mode: str
    app_env: str
    auto_create_schema: bool


def get_settings() -> Settings:
    return Settings(
        database_url=_env("DATABASE_URL", "sqlite+pysqlite:///:memory:"),
        redis_url=_env("REDIS_URL"),
        iam_mode=_env("IAM_MODE", "stub"),
        app_env=_env("APP_ENV", "local"),
        auto_create_schema=_env("AUTO_CREATE_SCHEMA", "true").lower() in {"1", "true", "yes"},
    )

