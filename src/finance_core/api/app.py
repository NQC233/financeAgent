"""FastAPI application — entry point for finance-core HTTP service."""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from finance_core.api.config import (
    FINANCE_CORE_HOST,
    FINANCE_CORE_LOG_LEVEL,
    FINANCE_CORE_PORT,
)
from finance_core.api.file_manager import cleanup_expired_tasks, ensure_upload_dir
from finance_core.api.routers.tasks import router as tasks_router
from finance_core.db.database import check_db_connection, dispose_engine

# ── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=getattr(logging, FINANCE_CORE_LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("finance_core.api")


# ── Lifecycle ───────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifecycle: create upload dir, verify DB on startup,
    clean expired on shutdown."""
    # Startup
    ensure_upload_dir()

    # Verify database connection
    db_ok = await check_db_connection()
    if db_ok:
        logger.info("API 服务启动 database=connected upload_dir=%s",
                    FINANCE_CORE_HOST)
    else:
        logger.warning("API 服务启动 database=disconnected — 继续运行但数据库功能不可用")

    yield

    # Shutdown
    await dispose_engine()
    cleaned = cleanup_expired_tasks()
    if cleaned > 0:
        logger.info("清理超期文件: %d 个任务目录", cleaned)


# ── Application ─────────────────────────────────────────────────────────────

app = FastAPI(
    title="finance-core API",
    description="个人财务核对机器人 — 对账核心服务",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS — allow AstrBot plugin to call from any origin
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount routers under /api/v1
app.include_router(tasks_router, prefix="/api/v1")


# ── Global exception handler ────────────────────────────────────────────────


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch-all handler for unhandled exceptions.

    Returns sanitized 500 response without exposing internal details.
    """
    logger.error("未处理异常 path=%s error=%s", request.url.path, exc, exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "内部服务异常",
            "error_type": "internal_error",
        },
    )


# ── Health check ────────────────────────────────────────────────────────────


@app.get("/health")
async def health_check():
    """Health check endpoint — includes database connection status."""
    db_ok = await check_db_connection()
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "disconnected",
    }


# ── CLI entry point ─────────────────────────────────────────────────────────


def main():
    """Run the API server via uvicorn."""
    import uvicorn

    uvicorn.run(
        "finance_core.api.app:app",
        host=FINANCE_CORE_HOST,
        port=FINANCE_CORE_PORT,
        log_level=FINANCE_CORE_LOG_LEVEL.lower(),
    )


if __name__ == "__main__":
    main()
