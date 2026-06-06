"""Data access layer — pure CRUD operations on database models.

Every function receives an ``AsyncSession`` as its first parameter so that
callers (services, tests) control the transaction boundary.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.db.models import (
    BillFile,
    MissingTransaction,
    MonthlyReport,
    Task,
    TransactionMatch,
    TransactionRecord as TransactionRecordDB,
)


# ── Task CRUD ─────────────────────────────────────────────────────────────────


async def create_task(
    db: AsyncSession,
    month: str,
    user_id: str = "default",
    task_id: str = "",
) -> Task:
    """Insert a new reconciliation task and return it."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    task = Task(
        task_id=task_id,
        user_id=user_id,
        month=month,
        status="created",
        created_at=now,
        updated_at=now,
    )
    db.add(task)
    await db.flush()
    return task


async def get_task_by_task_id(
    db: AsyncSession, task_id: str
) -> Task | None:
    """Look up a task by its public ``task_id``."""
    result = await db.execute(
        select(Task).where(Task.task_id == task_id)
    )
    return result.scalar_one_or_none()


async def get_tasks_by_month(
    db: AsyncSession,
    month: str,
    user_id: str = "default",
) -> list[Task]:
    """Return all tasks for a given month (and user)."""
    result = await db.execute(
        select(Task)
        .where(Task.month == month, Task.user_id == user_id)
        .order_by(Task.created_at.desc())
    )
    return list(result.scalars().all())


async def update_task_status(
    db: AsyncSession,
    task_id: str,
    status: str,
    error_message: str | None = None,
) -> Task:
    """Update the status (and optionally error_message) of a task."""
    task = await get_task_by_task_id(db, task_id)
    if task is None:
        raise ValueError(f"任务不存在: {task_id}")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    task.status = status
    task.updated_at = now
    if status in ("completed", "failed"):
        task.completed_at = now
    if error_message is not None:
        task.error_message = error_message
    await db.flush()
    return task


async def update_task_balance(
    db: AsyncSession, task_id: str, balance_text: str
) -> Task:
    """Save the balance text for a task."""
    task = await get_task_by_task_id(db, task_id)
    if task is None:
        raise ValueError(f"任务不存在: {task_id}")
    task.balance_text = balance_text
    task.updated_at = datetime.now(timezone.utc).replace(microsecond=0)
    await db.flush()
    return task


async def update_task_result(
    db: AsyncSession, task_id: str, result_json: dict
) -> Task:
    """Save the reconciliation result JSON."""
    task = await get_task_by_task_id(db, task_id)
    if task is None:
        raise ValueError(f"任务不存在: {task_id}")
    task.result_json = result_json
    task.updated_at = datetime.now(timezone.utc).replace(microsecond=0)
    await db.flush()
    return task


# ── BillFile CRUD ─────────────────────────────────────────────────────────────


async def create_bill_file(
    db: AsyncSession,
    task_id: str,
    file_id: str,
    role: str,
    detected_source: str,
    filename: str,
    row_count: int = 0,
) -> BillFile:
    """Create a bill_file record."""
    bf = BillFile(
        task_id=task_id,
        file_id=file_id,
        role=role,
        detected_source=detected_source,
        filename=filename,
        row_count=row_count,
    )
    db.add(bf)
    await db.flush()
    return bf


async def get_bill_files_by_task(
    db: AsyncSession, task_id: str
) -> list[BillFile]:
    """Return all bill files for a task."""
    result = await db.execute(
        select(BillFile).where(BillFile.task_id == task_id)
    )
    return list(result.scalars().all())


async def get_bill_file_by_role(
    db: AsyncSession, task_id: str, role: str
) -> BillFile | None:
    """Return the bill file with a specific role, or None."""
    result = await db.execute(
        select(BillFile).where(
            BillFile.task_id == task_id, BillFile.role == role
        )
    )
    return result.scalar_one_or_none()


# ── TransactionRecord CRUD ────────────────────────────────────────────────────


async def bulk_create_transaction_records(
    db: AsyncSession,
    task_id: str,
    records: list[dict],
) -> list[TransactionRecordDB]:
    """Bulk-insert transaction records.

    Each dict in *records* should have keys matching
    ``TransactionRecordDB`` columns.
    """
    if not records:
        return []
    orm_objs = [
        TransactionRecordDB(task_id=task_id, **r) for r in records
    ]
    db.add_all(orm_objs)
    await db.flush()
    return orm_objs


async def get_transaction_records_by_task(
    db: AsyncSession,
    task_id: str,
    source: str | None = None,
) -> list[TransactionRecordDB]:
    """Return transaction records for a task, optionally filtered by source."""
    stmt = select(TransactionRecordDB).where(
        TransactionRecordDB.task_id == task_id
    )
    if source is not None:
        stmt = stmt.where(TransactionRecordDB.source == source)
    stmt = stmt.order_by(TransactionRecordDB.transaction_time)
    result = await db.execute(stmt)
    return list(result.scalars().all())


# ── TransactionMatch CRUD ─────────────────────────────────────────────────────


async def bulk_create_matches(
    db: AsyncSession,
    task_id: str,
    matches: list[dict],
) -> list[TransactionMatch]:
    """Bulk-insert match records."""
    if not matches:
        return []
    orm_objs = [
        TransactionMatch(task_id=task_id, **m) for m in matches
    ]
    db.add_all(orm_objs)
    await db.flush()
    return orm_objs


async def get_matches_by_task(
    db: AsyncSession, task_id: str
) -> list[TransactionMatch]:
    """Return all matches for a task."""
    result = await db.execute(
        select(TransactionMatch).where(TransactionMatch.task_id == task_id)
    )
    return list(result.scalars().all())


# ── MissingTransaction CRUD ───────────────────────────────────────────────────


async def bulk_create_missing_transactions(
    db: AsyncSession,
    task_id: str,
    missing: list[dict],
) -> list[MissingTransaction]:
    """Bulk-insert missing-transaction records."""
    if not missing:
        return []
    orm_objs = [
        MissingTransaction(task_id=task_id, **m) for m in missing
    ]
    db.add_all(orm_objs)
    await db.flush()
    return orm_objs


async def get_missing_transactions_by_task(
    db: AsyncSession, task_id: str
) -> list[MissingTransaction]:
    """Return all missing transactions for a task."""
    result = await db.execute(
        select(MissingTransaction).where(
            MissingTransaction.task_id == task_id
        )
    )
    return list(result.scalars().all())


# ── MonthlyReport CRUD ────────────────────────────────────────────────────────


async def create_monthly_report(
    db: AsyncSession,
    task_id: str,
    month: str,
    summary_json: dict,
    missing_csv_path: str = "",
    report_md_path: str = "",
    expense_total: float | None = None,
    income_total: float | None = None,
    missing_count: int = 0,
    missing_amount: float | None = None,
) -> MonthlyReport:
    """Create a monthly report record."""
    report = MonthlyReport(
        task_id=task_id,
        month=month,
        summary_json=summary_json,
        missing_csv_path=missing_csv_path,
        report_md_path=report_md_path,
        expense_total=expense_total,
        income_total=income_total,
        missing_count=missing_count,
        missing_amount=missing_amount,
    )
    db.add(report)
    await db.flush()
    return report


async def get_monthly_report_by_task(
    db: AsyncSession, task_id: str
) -> MonthlyReport | None:
    """Return the report for a task, or None."""
    result = await db.execute(
        select(MonthlyReport).where(MonthlyReport.task_id == task_id)
    )
    return result.scalar_one_or_none()


async def get_monthly_report_by_month(
    db: AsyncSession,
    month: str,
    user_id: str = "default",
) -> MonthlyReport | None:
    """Return the latest report for a month."""
    result = await db.execute(
        select(MonthlyReport)
        .join(Task, MonthlyReport.task_id == Task.task_id)
        .where(MonthlyReport.month == month, Task.user_id == user_id)
        .order_by(MonthlyReport.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


# ── Transaction helpers for reconcile persistence ─────────────────────────────


def _txn_to_record_dict(
    txn,
    normalized_hash: str | None = None,
) -> dict:
    """Convert a business-layer ``TransactionRecord`` to a dict for DB insert.

    Returns a dict suitable for ``bulk_create_transaction_records``.
    """
    from decimal import Decimal

    amount = txn.amount
    if isinstance(amount, Decimal):
        amount = float(amount)

    # Serialize raw_data: convert Decimal → float for JSON compat
    raw = {}
    if txn.raw_data:
        for k, v in txn.raw_data.items():
            if isinstance(v, Decimal):
                raw[k] = float(v)
            elif hasattr(v, "isoformat"):
                raw[k] = v.isoformat()
            else:
                raw[k] = v
    else:
        raw = None

    return {
        "source": txn.source.value,
        "transaction_time": txn.transaction_time,
        "amount": amount,
        "direction": txn.direction.value,
        "account_name": txn.account_name,
        "counterparty": txn.counterparty,
        "category": txn.category,
        "subcategory": txn.subcategory,
        "description": txn.description,
        "special_type": txn.special_type,
        "raw_data": raw,
        "normalized_hash": normalized_hash,
    }
