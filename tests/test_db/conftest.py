"""Test fixtures for database tests.

Uses a dedicated test database. Tables must already exist (run migration first).
Each test function gets its own session that is rolled back after the test.
"""

from __future__ import annotations

import os
import sys

import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.sql import text as sa_text

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://finance:finance@localhost:5433/finance_core_test",
)


@pytest_asyncio.fixture(loop_scope="function")
async def _engine():
    """Create a fresh async engine for each test function."""
    engine = create_async_engine(TEST_DATABASE_URL, echo=False)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(loop_scope="function", autouse=True)
async def _clean_test_db(_engine):
    """Truncate all tables before each test to ensure isolation."""
    tables = [
        "monthly_report",
        "missing_transaction",
        "transaction_match",
        "transaction_record",
        "bill_file",
        "task",
    ]
    async with _engine.begin() as conn:
        for t in tables:
            await conn.execute(
                sa_text(f"TRUNCATE TABLE {t} RESTART IDENTITY CASCADE")
            )


@pytest_asyncio.fixture(loop_scope="function")
async def db(_engine):
    """Yield an async session. All changes are rolled back after the test."""
    session_factory = async_sessionmaker(
        _engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_factory() as session:
        yield session
        await session.rollback()
