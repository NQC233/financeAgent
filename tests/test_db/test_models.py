"""Tests for SQLAlchemy ORM models."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from finance_core.db.models import (
    BillFile,
    MissingTransaction,
    MonthlyReport,
    Task,
    TransactionMatch,
    TransactionRecord,
)


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0)


@pytest.mark.asyncio
class TestTaskModel:
    """Task model CRUD and constraints."""

    async def test_create_task(self, db):
        task = Task(
            task_id="tsk_test001",
            user_id="default",
            month="2026-05",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(task)
        await db.flush()

        assert task.id is not None
        assert task.task_id == "tsk_test001"
        assert task.status == "created"

    async def test_task_id_unique_constraint(self, db):
        t1 = Task(
            task_id="tsk_dup",
            user_id="default",
            month="2026-05",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(t1)
        await db.flush()

        t2 = Task(
            task_id="tsk_dup",
            user_id="default",
            month="2026-06",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(t2)
        with pytest.raises(IntegrityError):
            await db.flush()

    async def test_task_status_update(self, db):
        task = Task(
            task_id="tsk_update",
            user_id="default",
            month="2026-05",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(task)
        await db.flush()

        task.status = "completed"
        task.completed_at = _now()
        await db.flush()

        assert task.status == "completed"
        assert task.completed_at is not None


@pytest.mark.asyncio
class TestBillFileModel:
    """BillFile model CRUD and constraints."""

    async def test_create_bill_file(self, db):
        task = Task(
            task_id="tsk_bf01",
            user_id="default",
            month="2026-05",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(task)
        await db.flush()

        bf = BillFile(
            task_id="tsk_bf01",
            file_id="f_test01",
            role="wechat",
            detected_source="wechat",
            filename="wechat.xlsx",
            row_count=10,
        )
        db.add(bf)
        await db.flush()

        assert bf.id is not None
        assert bf.task_id == "tsk_bf01"
        assert bf.role == "wechat"

    async def test_bill_file_foreign_key(self, db):
        """BillFile with non-existent task_id should raise IntegrityError."""
        bf = BillFile(
            task_id="tsk_nonexistent",
            file_id="f_badfk",
            role="wechat",
            detected_source="wechat",
            filename="test.xlsx",
        )
        db.add(bf)
        with pytest.raises(IntegrityError):
            await db.flush()

    async def test_bill_file_unique_role_per_task(self, db):
        task = Task(
            task_id="tsk_role_uniq",
            user_id="default",
            month="2026-05",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(task)
        await db.flush()

        bf1 = BillFile(
            task_id="tsk_role_uniq",
            file_id="f_uniq1",
            role="wechat",
            detected_source="wechat",
            filename="w1.xlsx",
        )
        db.add(bf1)
        await db.flush()

        bf2 = BillFile(
            task_id="tsk_role_uniq",
            file_id="f_uniq2",
            role="wechat",  # same role
            detected_source="wechat",
            filename="w2.xlsx",
        )
        db.add(bf2)
        with pytest.raises(IntegrityError):
            await db.flush()


@pytest.mark.asyncio
class TestTransactionRecordModel:
    """TransactionRecord model CRUD."""

    async def test_create_transaction_record(self, db):
        task = Task(
            task_id="tsk_txn01",
            user_id="default",
            month="2026-05",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(task)
        await db.flush()

        txn = TransactionRecord(
            task_id="tsk_txn01",
            source="wechat",
            transaction_time=_now(),
            amount=35.50,
            direction="expense",
            account_name="微信零钱",
            counterparty="某商家",
            category="餐饮",
            description="午餐",
        )
        db.add(txn)
        await db.flush()

        assert txn.id is not None
        assert float(txn.amount) == 35.50
        assert txn.direction == "expense"


@pytest.mark.asyncio
class TestTransactionMatchModel:
    """TransactionMatch model CRUD and foreign keys."""

    async def test_create_match(self, db):
        task = Task(
            task_id="tsk_match01",
            user_id="default",
            month="2026-05",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(task)
        await db.flush()

        ext_txn = TransactionRecord(
            task_id="tsk_match01",
            source="wechat",
            transaction_time=_now(),
            amount=35.50,
            direction="expense",
        )
        qj_txn = TransactionRecord(
            task_id="tsk_match01",
            source="qianji_export",
            transaction_time=_now(),
            amount=35.50,
            direction="expense",
        )
        db.add_all([ext_txn, qj_txn])
        await db.flush()

        match = TransactionMatch(
            task_id="tsk_match01",
            external_txn_id=ext_txn.id,
            qianji_txn_id=qj_txn.id,
            match_level="strong",
            match_reason="金额、时间、商户匹配",
        )
        db.add(match)
        await db.flush()

        assert match.id is not None
        assert match.match_level == "strong"
        assert match.qianji_txn_id == qj_txn.id

    async def test_match_qianji_null(self, db):
        """Unmatched external transaction should have qianji_txn_id=None."""
        task = Task(
            task_id="tsk_unmatched",
            user_id="default",
            month="2026-05",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(task)
        await db.flush()

        ext_txn = TransactionRecord(
            task_id="tsk_unmatched",
            source="wechat",
            transaction_time=_now(),
            amount=99.00,
            direction="expense",
        )
        db.add(ext_txn)
        await db.flush()

        match = TransactionMatch(
            task_id="tsk_unmatched",
            external_txn_id=ext_txn.id,
            qianji_txn_id=None,
            match_level="unmatched",
            match_reason="未找到匹配",
        )
        db.add(match)
        await db.flush()

        assert match.qianji_txn_id is None


@pytest.mark.asyncio
class TestMissingTransactionModel:
    """MissingTransaction model CRUD."""

    async def test_create_missing(self, db):
        task = Task(
            task_id="tsk_missing01",
            user_id="default",
            month="2026-05",
            status="created",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(task)
        await db.flush()

        ext_txn = TransactionRecord(
            task_id="tsk_missing01",
            source="wechat",
            transaction_time=_now(),
            amount=50.00,
            direction="expense",
        )
        db.add(ext_txn)
        await db.flush()

        missing = MissingTransaction(
            task_id="tsk_missing01",
            external_txn_id=ext_txn.id,
            suggested_category="餐饮",
            suggested_account="微信零钱",
            treatment_type="normal_expense",
        )
        db.add(missing)
        await db.flush()

        assert missing.id is not None
        assert missing.treatment_type == "normal_expense"


@pytest.mark.asyncio
class TestMonthlyReportModel:
    """MonthlyReport model CRUD."""

    async def test_create_monthly_report(self, db):
        task = Task(
            task_id="tsk_report01",
            user_id="default",
            month="2026-05",
            status="completed",
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(task)
        await db.flush()

        report = MonthlyReport(
            task_id="tsk_report01",
            month="2026-05",
            summary_json={"status": "success", "missing_count": 3},
            missing_count=3,
            missing_amount=150.00,
        )
        db.add(report)
        await db.flush()

        assert report.id is not None
        assert report.month == "2026-05"
        assert report.missing_count == 3
