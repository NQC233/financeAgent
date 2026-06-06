"""Pydantic request and response models for the API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ── Request models ──────────────────────────────────────────────────────────


class TaskCreateRequest(BaseModel):
    month: str = Field(..., description="Target month in YYYY-MM format", min_length=7, max_length=7)


class BalanceSubmitRequest(BaseModel):
    balance_text: str = Field(..., description="Balance text content")


class ReconcileRequest(BaseModel):
    rules_config: dict[str, Any] | None = Field(
        default=None, description="Optional custom rules configuration"
    )


# ── Response models ─────────────────────────────────────────────────────────


class TaskResponse(BaseModel):
    task_id: str
    user_id: str = "default"
    month: str
    status: str  # created | files_uploaded | reconciling | completed | failed
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    error_message: str | None = None


class TaskListItem(BaseModel):
    """Summary item in a task list."""
    task_id: str
    month: str
    status: str
    created_at: datetime
    completed_at: datetime | None = None


class TaskListResponse(BaseModel):
    """Response for GET /api/v1/tasks."""
    tasks: list[TaskListItem]
    total: int


class FileUploadResponse(BaseModel):
    file_id: str
    role: str  # qianji_export | wechat | alipay | qianji_import_template
    detected_source: str
    filename: str
    row_count: int
    uploaded_at: datetime


class BalanceResponse(BaseModel):
    provided: bool
    account_count: int
    liability_count: int


class ReconcileResultSummary(BaseModel):
    month: str
    qianji_filtered: int
    wechat_filtered: int
    alipay_filtered: int
    match_strong: int
    match_medium: int
    match_weak: int
    match_unmatched: int
    missing_count: int
    missing_total: str
    processing_time_seconds: float


class ReconcileResponse(BaseModel):
    task_id: str
    status: str
    result_files: dict[str, str] | None = None
    summary: ReconcileResultSummary | None = None


class ReconcileResultResponse(BaseModel):
    """JSON summary of reconciliation result, structure matches summary-{month}.json."""
    month: str
    processed_at: str
    status: str
    counts: dict[str, Any]
    match_stats: dict[str, int]
    missing: dict[str, Any]
    special_count: int
    output_files: dict[str, str]
    rule_stats: dict[str, Any]
    mapping_stats: dict[str, int]
    category_stats: dict[str, int]
    special_policy_stats: dict[str, int]
    weak_match_stats: dict[str, int]
    balance_check: dict[str, Any]
    liability_summary: dict[str, Any]
    cashflow_summary: dict[str, Any]
    spending_by_category: list[dict[str, Any]]
    saving_rate: dict[str, Any]
    alerts: list[dict[str, Any]]
    credit_account_stats: dict[str, int]
    transfer_stats: dict[str, int]
    zero_amount_stats: dict[str, int]
    one_to_one_match_stats: dict[str, int]


class ErrorResponse(BaseModel):
    detail: str
    error_type: str
