"""Tests for repository (data access) functions."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from finance_core.db.repositories import (
    bulk_create_matches,
    bulk_create_missing_transactions,
    bulk_create_transaction_records,
    create_bill_file,
    create_monthly_report,
    create_task,
    get_bill_file_by_role,
    get_bill_files_by_task,
    get_matches_by_task,
    get_missing_transactions_by_task,
    get_monthly_report_by_month,
    get_monthly_report_by_task,
    get_task_by_task_id,
    get_tasks_by_month,
    get_transaction_records_by_task,
    update_task_balance,
    update_task_result,
    update_task_status,
)


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0)


@pytest.mark.asyncio
class TestTaskRepository:
    """Task CRUD via repository."""

    async def test_create_and_get(self, db):
        task = await create_task(db, month="2026-05", task_id="tsk_repo01")
        await db.flush()

        fetched = await get_task_by_task_id(db, "tsk_repo01")
        assert fetched is not None
        assert fetched.month == "2026-05"
        assert fetched.status == "created"
        assert fetched.user_id == "default"

    async def test_update_status(self, db):
        await create_task(db, month="2026-05", task_id="tsk_repo02")
        await db.flush()

        updated = await update_task_status(db, "tsk_repo02", "files_uploaded")
        assert updated.status == "files_uploaded"

        # Completed should set completed_at
        completed = await update_task_status(db, "tsk_repo02", "completed")
        assert completed.status == "completed"
        assert completed.completed_at is not None

    async def test_update_status_with_error(self, db):
        await create_task(db, month="2026-05", task_id="tsk_repo03")
        await db.flush()

        updated = await update_task_status(
            db, "tsk_repo03", "failed", error_message="对账失败"
        )
        assert updated.status == "failed"
        assert updated.error_message == "对账失败"

    async def test_update_task_nonexistent(self, db):
        with pytest.raises(ValueError, match="任务不存在"):
            await update_task_status(db, "tsk_nonexistent", "completed")

    async def test_get_tasks_by_month(self, db):
        await create_task(db, month="2026-05", task_id="tsk_m05_1")
        await create_task(db, month="2026-05", task_id="tsk_m05_2")
        await create_task(db, month="2026-06", task_id="tsk_m06_1")
        await db.flush()

        may_tasks = await get_tasks_by_month(db, "2026-05")
        assert len(may_tasks) == 2
        assert all(t.month == "2026-05" for t in may_tasks)

        june_tasks = await get_tasks_by_month(db, "2026-06")
        assert len(june_tasks) == 1

        empty = await get_tasks_by_month(db, "2026-07")
        assert len(empty) == 0

    async def test_update_balance(self, db):
        await create_task(db, month="2026-05", task_id="tsk_bal")
        await db.flush()

        balance_text = "总资产: 10000\n微信零钱: 500"
        updated = await update_task_balance(db, "tsk_bal", balance_text)
        assert updated.balance_text == balance_text

    async def test_update_result(self, db):
        await create_task(db, month="2026-05", task_id="tsk_res")
        await db.flush()

        result = {"status": "success", "missing_count": 3}
        updated = await update_task_result(db, "tsk_res", result)
        assert updated.result_json == result


@pytest.mark.asyncio
class TestBillFileRepository:
    """BillFile CRUD via repository."""

    async def test_create_and_list(self, db):
        await create_task(db, month="2026-05", task_id="tsk_bf_repo")
        await db.flush()

        await create_bill_file(
            db,
            task_id="tsk_bf_repo",
            file_id="f_bf_01",
            role="wechat",
            detected_source="wechat",
            filename="test.xlsx",
            row_count=10,
        )
        await db.flush()

        files = await get_bill_files_by_task(db, "tsk_bf_repo")
        assert len(files) == 1
        assert files[0].role == "wechat"

    async def test_get_by_role(self, db):
        await create_task(db, month="2026-05", task_id="tsk_bf_role")
        await db.flush()

        await create_bill_file(
            db, task_id="tsk_bf_role", file_id="f_wx", role="wechat",
            detected_source="wechat", filename="wx.xlsx",
        )
        await create_bill_file(
            db, task_id="tsk_bf_role", file_id="f_al", role="alipay",
            detected_source="alipay", filename="al.csv",
        )
        await db.flush()

        wx = await get_bill_file_by_role(db, "tsk_bf_role", "wechat")
        assert wx is not None
        assert wx.filename == "wx.xlsx"

        al = await get_bill_file_by_role(db, "tsk_bf_role", "alipay")
        assert al is not None
        assert al.filename == "al.csv"

        none_role = await get_bill_file_by_role(db, "tsk_bf_role", "nonexistent")
        assert none_role is None


@pytest.mark.asyncio
class TestTransactionRecordRepository:
    """Transaction record bulk insert and query."""

    async def test_bulk_create_and_query(self, db):
        await create_task(db, month="2026-05", task_id="tsk_txn_repo")
        await db.flush()

        records = [
            {
                "source": "wechat",
                "transaction_time": _now(),
                "amount": 35.50,
                "direction": "expense",
                "account_name": "微信零钱",
                "counterparty": "某商家",
                "category": "餐饮",
                "description": "午餐",
            },
            {
                "source": "wechat",
                "transaction_time": _now(),
                "amount": 100.00,
                "direction": "expense",
                "account_name": "微信零钱",
                "counterparty": "超市",
                "category": "购物",
                "description": "购物",
            },
            {
                "source": "qianji_export",
                "transaction_time": _now(),
                "amount": 35.50,
                "direction": "expense",
                "account_name": "微信零钱",
                "counterparty": "",
                "category": "餐饮",
                "description": "午餐",
            },
        ]

        created = await bulk_create_transaction_records(db, "tsk_txn_repo", records)
        await db.flush()

        assert len(created) == 3
        for obj in created:
            assert obj.id is not None
            assert obj.task_id == "tsk_txn_repo"

        # Query by source
        wechat_only = await get_transaction_records_by_task(
            db, "tsk_txn_repo", source="wechat"
        )
        assert len(wechat_only) == 2

        qianji_only = await get_transaction_records_by_task(
            db, "tsk_txn_repo", source="qianji_export"
        )
        assert len(qianji_only) == 1

        all_txns = await get_transaction_records_by_task(db, "tsk_txn_repo")
        assert len(all_txns) == 3

    async def test_bulk_create_empty(self, db):
        await create_task(db, month="2026-05", task_id="tsk_empty")
        await db.flush()

        result = await bulk_create_transaction_records(db, "tsk_empty", [])
        assert result == []


@pytest.mark.asyncio
class TestMatchRepository:
    """Match repository bulk insert and query."""

    async def test_bulk_create_matches(self, db):
        await create_task(db, month="2026-05", task_id="tsk_match_repo")
        await db.flush()

        # Create transaction records first
        txns = await bulk_create_transaction_records(
            db, "tsk_match_repo",
            [
                {"source": "wechat", "transaction_time": _now(),
                 "amount": 35.50, "direction": "expense"},
                {"source": "qianji_export", "transaction_time": _now(),
                 "amount": 35.50, "direction": "expense"},
                {"source": "wechat", "transaction_time": _now(),
                 "amount": 99.00, "direction": "expense"},
            ],
        )
        await db.flush()

        matches = [
            {
                "external_txn_id": txns[0].id,
                "qianji_txn_id": txns[1].id,
                "match_level": "strong",
                "match_reason": "金额、时间匹配",
            },
            {
                "external_txn_id": txns[2].id,
                "qianji_txn_id": None,
                "match_level": "unmatched",
                "match_reason": "未找到匹配",
            },
        ]

        created = await bulk_create_matches(db, "tsk_match_repo", matches)
        await db.flush()

        assert len(created) == 2

        fetched = await get_matches_by_task(db, "tsk_match_repo")
        assert len(fetched) == 2
        assert fetched[0].match_level == "strong"
        assert fetched[1].match_level == "unmatched"
        assert fetched[1].qianji_txn_id is None


@pytest.mark.asyncio
class TestMissingTransactionRepository:
    """Missing transaction repository bulk insert and query."""

    async def test_bulk_create_missing(self, db):
        await create_task(db, month="2026-05", task_id="tsk_missing_repo")
        await db.flush()

        txns = await bulk_create_transaction_records(
            db, "tsk_missing_repo",
            [
                {"source": "wechat", "transaction_time": _now(),
                 "amount": 50.00, "direction": "expense"},
                {"source": "alipay", "transaction_time": _now(),
                 "amount": 20.00, "direction": "expense"},
            ],
        )
        await db.flush()

        missing = [
            {
                "external_txn_id": txns[0].id,
                "suggested_category": "餐饮",
                "suggested_account": "微信零钱",
                "treatment_type": "normal_expense",
            },
            {
                "external_txn_id": txns[1].id,
                "suggested_category": "交通",
                "suggested_account": "支付宝余额",
                "treatment_type": "fee_expense",
            },
        ]

        created = await bulk_create_missing_transactions(
            db, "tsk_missing_repo", missing
        )
        await db.flush()

        assert len(created) == 2

        fetched = await get_missing_transactions_by_task(db, "tsk_missing_repo")
        assert len(fetched) == 2
        treatment_types = {m.treatment_type for m in fetched}
        assert "normal_expense" in treatment_types
        assert "fee_expense" in treatment_types


@pytest.mark.asyncio
class TestMonthlyReportRepository:
    """MonthlyReport repository CRUD."""

    async def test_create_and_get_by_task(self, db):
        await create_task(db, month="2026-05", task_id="tsk_rep_repo")
        await db.flush()

        summary = {"status": "success", "missing_count": 5}
        report = await create_monthly_report(
            db,
            task_id="tsk_rep_repo",
            month="2026-05",
            summary_json=summary,
            missing_count=5,
            missing_amount=250.00,
        )
        await db.flush()

        assert report.id is not None

        fetched = await get_monthly_report_by_task(db, "tsk_rep_repo")
        assert fetched is not None
        assert fetched.month == "2026-05"
        assert fetched.missing_count == 5

    async def test_get_by_month(self, db):
        await create_task(db, month="2026-05", task_id="tsk_rep_month")
        await db.flush()

        await create_monthly_report(
            db, task_id="tsk_rep_month", month="2026-05",
            summary_json={"status": "success"},
        )
        await db.flush()

        fetched = await get_monthly_report_by_month(db, "2026-05")
        assert fetched is not None
        assert fetched.task_id == "tsk_rep_month"

        not_found = await get_monthly_report_by_month(db, "2026-06")
        assert not_found is None
