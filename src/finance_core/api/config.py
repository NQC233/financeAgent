"""API configuration from environment variables."""

from __future__ import annotations

import os
from pathlib import Path


def _env(key: str, default: str) -> str:
    return os.environ.get(key, default)


FINANCE_CORE_HOST: str = _env("FINANCE_CORE_HOST", "0.0.0.0")
FINANCE_CORE_PORT: int = int(_env("FINANCE_CORE_PORT", "8900"))
FINANCE_CORE_UPLOAD_DIR: Path = Path(
    _env("FINANCE_CORE_UPLOAD_DIR", "/tmp/finance_core_uploads")
)
FINANCE_CORE_RETENTION_DAYS: int = int(
    _env("FINANCE_CORE_RETENTION_DAYS", "7")
)
FINANCE_CORE_LOG_LEVEL: str = _env("FINANCE_CORE_LOG_LEVEL", "INFO")
FINANCE_CORE_DATABASE_URL: str = _env(
    "FINANCE_CORE_DATABASE_URL",
    "postgresql+asyncpg://finance:finance@localhost:5433/finance_core"
)
