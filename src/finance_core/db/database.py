"""Database engine, session factory, and FastAPI dependency.

Uses lazy initialization so that the async engine is created in the
event loop that first uses it — this avoids event-loop conflicts
when running tests.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

logger = logging.getLogger(__name__)

# Lazy-initialised globals
_engine = None
_async_session_maker = None


def _get_url() -> str:
    from finance_core.api.config import FINANCE_CORE_DATABASE_URL
    return FINANCE_CORE_DATABASE_URL


def _safe_database_url(url: str) -> str:
    """Return a sanitised representation of the database URL for logging."""
    import re

    m = re.match(
        r"postgresql\+asyncpg://[^:]+:[^@]+@([^/]+)/(.+)",
        url,
    )
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    m2 = re.match(r".+@(.+)", url)
    if m2:
        return m2.group(1)
    return "<unknown>"


def _get_engine():
    """Return the (lazily-created) async engine."""
    global _engine
    if _engine is None:
        url = _get_url()
        _engine = create_async_engine(
            url,
            echo=False,
            pool_size=5,
            max_overflow=10,
            pool_pre_ping=True,
        )
        logger.debug("数据库引擎已创建 host=%s", _safe_database_url(url))
    return _engine


def _get_session_maker():
    """Return the (lazily-created) session factory."""
    global _async_session_maker
    if _async_session_maker is None:
        _async_session_maker = async_sessionmaker(
            _get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _async_session_maker


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency injection: yield an async database session."""
    session_maker = _get_session_maker()
    async with session_maker() as session:
        try:
            yield session
        finally:
            await session.close()


async def check_db_connection() -> bool:
    """Verify the database connection is alive."""
    try:
        engine = _get_engine()
        async with engine.begin() as conn:
            await conn.run_sync(lambda _: None)
        logger.info("数据库连接成功 host=%s", _safe_database_url(_get_url()))
        return True
    except Exception as e:
        logger.error("数据库连接失败 host=%s error=%s",
                     _safe_database_url(_get_url()), e)
        return False


async def dispose_engine() -> None:
    """Dispose the database engine and release all connections."""
    global _engine, _async_session_maker
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _async_session_maker = None
        logger.info("数据库连接池已释放")
