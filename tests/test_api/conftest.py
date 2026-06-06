"""Test fixtures for API tests.

Uses httpx.AsyncClient with per-function database engine to avoid
event-loop conflicts with asyncpg.
"""

from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from sqlalchemy.sql import text as sa_text  # noqa: E402

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://finance:finance@localhost:5433/finance_core_test",
)


@pytest_asyncio.fixture(loop_scope="function")
async def _test_engine():
    """Create a fresh engine bound to the current event loop."""
    engine = create_async_engine(TEST_DATABASE_URL, echo=False)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(loop_scope="function", autouse=True)
async def _clean_test_db(_test_engine):
    """Truncate all tables before each test to ensure test isolation."""
    tables = [
        "monthly_report",
        "missing_transaction",
        "transaction_match",
        "transaction_record",
        "bill_file",
        "task",
    ]
    async with _test_engine.begin() as conn:
        for t in tables:
            await conn.execute(
                sa_text(f"TRUNCATE TABLE {t} RESTART IDENTITY CASCADE")
            )


@pytest_asyncio.fixture(loop_scope="function")
async def _test_db(_test_engine):
    """Provide a session factory and override FastAPI's database dependency."""
    from finance_core.api.app import app as fastapi_app
    from finance_core.db import database as db_mod

    session_factory = async_sessionmaker(
        _test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async def _override_get_db():
        async with session_factory() as session:
            try:
                yield session
            finally:
                await session.close()

    # Override the get_db dependency in the FastAPI app
    fastapi_app.dependency_overrides[db_mod.get_db] = _override_get_db

    # Also mock check_db_connection to use our test engine
    async def _check_db():
        try:
            async with _test_engine.begin() as conn:
                await conn.run_sync(lambda _: None)
            return True
        except Exception:
            return False

    async def _dispose():
        pass  # handled by the engine fixture

    with patch.object(db_mod, "check_db_connection", side_effect=_check_db):
        with patch.object(db_mod, "dispose_engine", side_effect=_dispose):
            yield session_factory

    fastapi_app.dependency_overrides.pop(db_mod.get_db, None)


@pytest_asyncio.fixture(loop_scope="function")
async def client(_test_db):
    """Async HTTP client for testing the FastAPI app."""
    from finance_core.api.app import app as fastapi_app

    transport = ASGITransport(app=fastapi_app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as ac:
        yield ac


@pytest.fixture
def sample_files_dir():
    """Path to sanitized sample files."""
    from pathlib import Path
    return Path(__file__).parent.parent.parent / "samples" / "sanitized"


@pytest.fixture
def sample_qianji_export(sample_files_dir):
    """Read sanitized qianji_export CSV content."""
    path = sample_files_dir / "qianji_export.csv"
    if path.exists():
        return path.read_bytes()
    return None


@pytest.fixture
def sample_wechat(sample_files_dir):
    """Path to sample WeChat XLSX file."""
    path = sample_files_dir / "wechat.xlsx"
    if path.exists():
        return path.read_bytes()
    return None


@pytest.fixture
def sample_alipay(sample_files_dir):
    """Read sanitized alipay CSV content."""
    path = sample_files_dir / "alipay.csv"
    if path.exists():
        return path.read_bytes()
    return None


@pytest.fixture
def sample_qianji_template(sample_files_dir):
    """Read sanitized qianji_import_template CSV content."""
    path = sample_files_dir / "qianji_import_template.csv"
    if path.exists():
        return path.read_bytes()
    return None
