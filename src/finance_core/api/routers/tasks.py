"""Task-related API routes."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.api.schemas import (
    BalanceResponse,
    BalanceSubmitRequest,
    ErrorResponse,
    FileUploadResponse,
    ReconcileRequest,
    ReconcileResponse,
    TaskCreateRequest,
    TaskListResponse,
    TaskResponse,
)
from finance_core.api.services import (
    create_task_service,
    get_reconcile_result_service,
    get_result_file_path,
    get_task_status_service,
    list_tasks_service,
    submit_balance_service,
    trigger_reconcile_service,
    upload_file_service,
)
from finance_core.db.database import get_db

logger = logging.getLogger(__name__)

router = APIRouter()


# ── Error helpers ───────────────────────────────────────────────────────────


def _http_error(status_code: int, detail: str, error_type: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"detail": detail, "error_type": error_type},
    )


# ── Routes ──────────────────────────────────────────────────────────────────


@router.post(
    "/tasks",
    response_model=TaskResponse,
    status_code=201,
    responses={
        400: {"model": ErrorResponse, "description": "Bad request"},
    },
)
async def create_task_endpoint(
    req: TaskCreateRequest,
    db: AsyncSession = Depends(get_db),
):
    """Create a new reconciliation task."""
    try:
        return await create_task_service(db, req.month)
    except ValueError as e:
        raise _http_error(400, str(e), "bad_request")


@router.get(
    "/tasks",
    response_model=TaskListResponse,
)
async def list_tasks_endpoint(
    month: str | None = Query(default=None, description="筛选月份 YYYY-MM"),
    db: AsyncSession = Depends(get_db),
):
    """List tasks, optionally filtered by month."""
    return await list_tasks_service(db, month)


@router.post(
    "/tasks/{task_id}/files",
    response_model=FileUploadResponse,
    status_code=201,
    responses={
        400: {"model": ErrorResponse, "description": "Bad request"},
        404: {"model": ErrorResponse, "description": "Task not found"},
        409: {"model": ErrorResponse, "description": "Conflict"},
        415: {"model": ErrorResponse, "description": "Unsupported media type"},
    },
)
async def upload_file_endpoint(
    task_id: str,
    file: UploadFile = File(...),
    role: str | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Upload a bill file for a task.

    - **role**: Optional file role (qianji_export, wechat, alipay, qianji_import_template).
    If omitted, the source is auto-detected.
    """
    if role is not None and role not in (
        "qianji_export", "wechat", "alipay", "qianji_import_template"
    ):
        raise _http_error(400, f"未知文件角色: {role}", "bad_request")

    content = await file.read()
    if not content or len(content) == 0:
        raise _http_error(400, "文件为空", "bad_request")

    try:
        return await upload_file_service(
            db=db,
            task_id=task_id,
            filename=file.filename or "uploaded_file",
            content=content,
            role=role,
        )
    except ValueError as e:
        msg = str(e)
        if "任务不存在" in msg:
            raise _http_error(404, msg, "not_found")
        if "该角色文件已上传" in msg:
            raise _http_error(409, msg, "conflict")
        if "状态不允许" in msg:
            raise _http_error(409, msg, "conflict")
        if "识别失败" in msg:
            raise _http_error(415, msg, "unsupported_media_type")
        raise _http_error(400, msg, "bad_request")


@router.post(
    "/tasks/{task_id}/balance",
    response_model=BalanceResponse,
    responses={
        400: {"model": ErrorResponse, "description": "Bad request"},
        404: {"model": ErrorResponse, "description": "Task not found"},
    },
)
async def submit_balance_endpoint(
    task_id: str,
    req: BalanceSubmitRequest,
    db: AsyncSession = Depends(get_db),
):
    """Submit balance text for a task."""
    try:
        return await submit_balance_service(db, task_id, req.balance_text)
    except ValueError as e:
        msg = str(e)
        if "任务不存在" in msg:
            raise _http_error(404, msg, "not_found")
        if "状态不允许" in msg:
            raise _http_error(409, msg, "conflict")
        raise _http_error(400, msg, "bad_request")


@router.post(
    "/tasks/{task_id}/reconcile",
    response_model=ReconcileResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Task not found"},
        409: {"model": ErrorResponse, "description": "Conflict"},
        422: {"model": ErrorResponse, "description": "Validation error"},
        500: {"model": ErrorResponse, "description": "Internal error"},
    },
)
async def trigger_reconcile_endpoint(
    task_id: str,
    req: ReconcileRequest | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Trigger reconciliation for a task.

    Optionally accepts a custom rules_config JSON object.
    """
    try:
        rules_config = req.rules_config if req else None
        result = await trigger_reconcile_service(db, task_id, rules_config)
        if result.status == "failed":
            raise _http_error(500, "对账处理失败", "internal_error")
        return result
    except ValueError as e:
        msg = str(e)
        if "任务不存在" in msg:
            raise _http_error(404, msg, "not_found")
        if "状态不允许" in msg or "缺少必要文件" in msg:
            raise _http_error(409, msg, "conflict")
        if "规则配置校验失败" in msg:
            raise _http_error(422, msg, "validation_error")
        raise _http_error(400, msg, "bad_request")


@router.get(
    "/tasks/{task_id}",
    response_model=TaskResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Task not found"},
    },
)
async def get_task_endpoint(
    task_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get task status."""
    result = await get_task_status_service(db, task_id)
    if result is None:
        raise _http_error(404, f"任务不存在: {task_id}", "not_found")
    return result


@router.get(
    "/tasks/{task_id}/result",
    responses={
        404: {"model": ErrorResponse, "description": "Task not found"},
    },
)
async def get_task_result_endpoint(
    task_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get reconciliation result summary (JSON)."""
    result = await get_reconcile_result_service(db, task_id)
    if result is None:
        task = await get_task_status_service(db, task_id)
        if task is None:
            raise _http_error(404, f"任务不存在: {task_id}", "not_found")
        raise _http_error(
            404 if task.status != "completed" else 500,
            "对账结果不可用",
            "not_found" if task.status != "completed" else "internal_error",
        )
    return result


@router.get(
    "/tasks/{task_id}/files/{file_id}/download",
    responses={
        404: {"model": ErrorResponse, "description": "File not found"},
    },
)
async def download_result_file_endpoint(
    task_id: str,
    file_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Download a result file.

    Valid file_id values: missing_csv, report_md, summary_json.
    """
    task = await get_task_status_service(db, task_id)
    if task is None:
        raise _http_error(404, f"任务不存在: {task_id}", "not_found")

    if task.status != "completed":
        raise _http_error(409, "对账尚未完成", "conflict")

    filepath = get_result_file_path(task_id, file_id)
    if filepath is None or not filepath.exists():
        raise _http_error(404, f"文件不存在: {file_id}", "not_found")

    media_type = "application/octet-stream"
    if filepath.suffix == ".csv":
        media_type = "text/csv"
    elif filepath.suffix == ".md":
        media_type = "text/markdown"
    elif filepath.suffix == ".json":
        media_type = "application/json"

    return FileResponse(
        path=str(filepath),
        filename=filepath.name,
        media_type=media_type,
    )
