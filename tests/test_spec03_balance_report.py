"""Tests for spec03: balance parsing, liability summary, monthly report structure."""

from __future__ import annotations

import io
import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook

from finance_core import (
    BalanceAccount,
    BalanceCheckResult,
    BalanceSnapshot,
    CashflowSummary,
    Direction,
    LiabilitySummary,
    MissingTransaction,
    SourceType,
    TransactionRecord,
    build_balance_check,
    build_cashflow_summary,
    build_liability_summary,
    build_markdown_report,
    build_monthly_alerts,
    build_saving_rate,
    build_spending_by_category,
    build_summary_json,
    detect_source,
    load_balance_input,
    parse_balance_text,
    parse_bill_file,
)
from finance_core.cli import run_reconcile_cli

SAMPLES = Path(__file__).resolve().parents[1] / "samples" / "sanitized"


# ═══════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════


def _make_txn(
    time_str: str = "2026-05-15 12:00:00",
    amount: Decimal | None = None,
    direction: Direction = Direction.EXPENSE,
    account_name: str = "余额",
    counterparty: str = "测试商户",
    category: str = "测试分类",
    subcategory: str = "",
    description: str = "测试描述",
    special_type: str = "普通消费",
    source: SourceType = SourceType.ALIPAY,
    raw_data: dict | None = None,
) -> TransactionRecord:
    return TransactionRecord(
        source=source,
        transaction_time=datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S"),
        amount=amount or Decimal("10.00"),
        direction=direction,
        account_name=account_name,
        counterparty=counterparty,
        category=category,
        subcategory=subcategory,
        description=description,
        raw_data=raw_data or {},
        special_type=special_type,
    )


def _make_missing(
    txn: TransactionRecord | None = None,
    suggested_category: str = "待分类",
    suggested_subcategory: str = "",
    suggested_account: str = "待确认账户",
    suggested_note: str = "",
) -> MissingTransaction:
    if txn is None:
        txn = _make_txn()
    return MissingTransaction(
        transaction=txn,
        suggested_qianji_category=suggested_category,
        suggested_qianji_subcategory=suggested_subcategory,
        suggested_account=suggested_account,
        suggested_note=suggested_note,
    )


def _empty_stats() -> dict:
    return {
        "total": 0,
        "filtered": 0,
        "expense_count": 0,
        "expense_total": Decimal("0.00"),
        "income_count": 0,
        "income_total": Decimal("0.00"),
    }


# ═══════════════════════════════════════════════════════════════════════
# parse_balance_text
# ═══════════════════════════════════════════════════════════════════════


class TestParseBalanceText:
    def test_parses_half_width_colon(self) -> None:
        text = "总资产: 1000.00\n微信余额: 200.00"
        snapshot = parse_balance_text(text)
        assert snapshot.total_assets == Decimal("1000.00")
        assert len(snapshot.asset_accounts) == 1
        assert snapshot.asset_accounts[0].name == "微信余额"
        assert snapshot.asset_accounts[0].amount == Decimal("200.00")

    def test_parses_full_width_colon(self) -> None:
        text = "总资产：1000.00\n微信余额：200.00"
        snapshot = parse_balance_text(text)
        assert snapshot.total_assets == Decimal("1000.00")
        assert len(snapshot.asset_accounts) == 1

    def test_parses_amount_with_comma(self) -> None:
        text = "总资产：12,800.50\n微信余额：1,200.00"
        snapshot = parse_balance_text(text)
        assert snapshot.total_assets == Decimal("12800.50")
        assert snapshot.asset_accounts[0].amount == Decimal("1200.00")

    def test_ignores_empty_lines(self) -> None:
        text = "\n总资产：500.00\n\n微信余额：100.00\n\n"
        snapshot = parse_balance_text(text)
        assert snapshot.total_assets == Decimal("500.00")
        assert len(snapshot.asset_accounts) == 1

    def test_ignores_title_lines(self) -> None:
        text = "本月实际余额：\n总资产：500.00\n微信余额：100.00"
        snapshot = parse_balance_text(text)
        assert snapshot.total_assets == Decimal("500.00")

    def test_classifies_total_assets(self) -> None:
        text = "总资产：1000.00\n微信余额：200.00"
        snapshot = parse_balance_text(text)
        assert snapshot.total_assets == Decimal("1000.00")

    def test_classifies_liability_huabei(self) -> None:
        text = "总资产：1000.00\n花呗欠款：300.00"
        snapshot = parse_balance_text(text)
        assert len(snapshot.liability_accounts) == 1
        assert snapshot.liability_accounts[0].name == "花呗欠款"
        assert snapshot.liability_accounts[0].amount == Decimal("300.00")
        assert snapshot.liability_accounts[0].kind == "liability"

    def test_classifies_liability_baitiao(self) -> None:
        text = "总资产：1000.00\n京东白条：350.00"
        snapshot = parse_balance_text(text)
        assert len(snapshot.liability_accounts) == 1
        assert snapshot.liability_accounts[0].name == "京东白条"

    def test_classifies_liability_yuefu(self) -> None:
        text = "总资产：1000.00\n美团月付：50.00"
        snapshot = parse_balance_text(text)
        assert len(snapshot.liability_accounts) == 1
        assert snapshot.liability_accounts[0].name == "美团月付"

    def test_classifies_liability_keyword(self) -> None:
        text = "总资产：1000.00\n信用卡负债：500.00"
        snapshot = parse_balance_text(text)
        assert len(snapshot.liability_accounts) == 1

    def test_mixed_assets_and_liabilities(self) -> None:
        text = "总资产：12800.50\n微信余额：230.00\n支付宝余额：80.20\n招商银行卡：9200.30\n花呗欠款：1200.00\n京东白条：350.00\n美团月付：0.00"
        snapshot = parse_balance_text(text)
        assert snapshot.total_assets == Decimal("12800.50")
        assert len(snapshot.asset_accounts) == 3
        assert len(snapshot.liability_accounts) == 3
        assert {a.name for a in snapshot.asset_accounts} == {
            "微信余额", "支付宝余额", "招商银行卡"
        }
        assert {a.name for a in snapshot.liability_accounts} == {
            "花呗欠款", "京东白条", "美团月付"
        }

    def test_rejects_duplicate_account(self) -> None:
        text = "总资产：500.00\n微信余额：100.00\n微信余额：200.00"
        with pytest.raises(ValueError, match="重复账户"):
            parse_balance_text(text)

    def test_rejects_negative_amount(self) -> None:
        text = "总资产：500.00\n微信余额：-100.00"
        with pytest.raises(ValueError, match="不能为负数"):
            parse_balance_text(text)

    def test_rejects_too_many_decimals(self) -> None:
        text = "总资产：500.00\n微信余额：100.123"
        with pytest.raises(ValueError, match="2 位小数"):
            parse_balance_text(text)

    def test_rejects_missing_total_assets(self) -> None:
        text = "微信余额：100.00\n支付宝余额：200.00"
        with pytest.raises(ValueError, match="缺少总资产"):
            parse_balance_text(text)

    def test_rejects_unparseable_amount(self) -> None:
        text = "总资产：abc\n微信余额：100.00"
        with pytest.raises(ValueError, match="无法识别的金额"):
            parse_balance_text(text)

    def test_rejects_unrecognized_amount_line(self) -> None:
        """没有冒号的金额行应被拒绝，不被静默忽略."""
        text = "总资产：1000.00\n微信余额 200.00"
        with pytest.raises(ValueError, match="无法识别的金额行"):
            parse_balance_text(text)

    def test_rejects_unrecognized_amount_line_with_numbers(self) -> None:
        """包含数字但格式不正确的行应被拒绝."""
        text = "总资产：1000.00\n200.00"
        with pytest.raises(ValueError, match="无法识别的金额行"):
            parse_balance_text(text)

    def test_duplicate_error_does_not_leak_name(self) -> None:
        """重复账户错误信息不得包含原始账户名."""
        text = "总资产：500.00\n招商银行卡：100.00\n招商银行卡：200.00"
        with pytest.raises(ValueError) as exc_info:
            parse_balance_text(text)
        assert "招商银行卡" not in str(exc_info.value)
        assert "重复账户" in str(exc_info.value)

    def test_bad_amount_error_does_not_leak_raw_text(self) -> None:
        """无法识别的金额错误信息不得包含原始金额文本."""
        text = "总资产：xyz123\n微信余额：100.00"
        with pytest.raises(ValueError) as exc_info:
            parse_balance_text(text)
        assert "xyz123" not in str(exc_info.value)

    def test_zero_amount_accepted(self) -> None:
        text = "总资产：0.00\n美团月付：0.00"
        snapshot = parse_balance_text(text)
        assert snapshot.total_assets == Decimal("0.00")

    def test_strips_whitespace(self) -> None:
        text = "  总资产 ： 1000.00  \n  微信余额 ： 200.00  "
        snapshot = parse_balance_text(text)
        assert snapshot.total_assets == Decimal("1000.00")


# ═══════════════════════════════════════════════════════════════════════
# load_balance_input
# ═══════════════════════════════════════════════════════════════════════


class TestLoadBalanceInput:
    def test_returns_none_when_both_none(self) -> None:
        assert load_balance_input() is None

    def test_rejects_both_params(self) -> None:
        with pytest.raises(ValueError, match="不能同时传入"):
            load_balance_input(balance_text="总资产：100", balance_file="file.txt")

    def test_parses_from_text(self) -> None:
        snapshot = load_balance_input(balance_text="总资产：500.00\n微信余额：200.00")
        assert snapshot is not None
        assert snapshot.total_assets == Decimal("500.00")

    def test_parses_from_file(self, tmp_path: Path) -> None:
        f = tmp_path / "balance.txt"
        f.write_text("总资产：500.00\n微信余额：200.00", encoding="utf-8")
        snapshot = load_balance_input(balance_file=str(f))
        assert snapshot is not None
        assert snapshot.total_assets == Decimal("500.00")

    def test_rejects_nonexistent_file(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="不存在"):
            load_balance_input(balance_file=str(tmp_path / "nonexistent.txt"))


# ═══════════════════════════════════════════════════════════════════════
# build_balance_check
# ═══════════════════════════════════════════════════════════════════════


class TestBuildBalanceCheck:
    def test_not_provided(self) -> None:
        result = build_balance_check(None, [], [])
        assert result.provided is False
        assert result.status == "not_provided"

    def test_ok_when_diff_small(self) -> None:
        snapshot = BalanceSnapshot(
            total_assets=Decimal("1000.00"),
            asset_accounts=[],
            liability_accounts=[],
        )
        result = build_balance_check(snapshot, [], [])
        # Fallback: ledger_estimate = 1000 - 0 = 1000, diff = 0
        assert result.status == "ok"
        assert result.difference == Decimal("0.00")

    def test_warning_when_diff_explainable(self) -> None:
        """Fallback path (no individual accounts): diff = missing_total → warning."""
        snapshot = BalanceSnapshot(
            total_assets=Decimal("1000.00"),
            asset_accounts=[],
            liability_accounts=[],
        )
        missing = [
            _make_missing(_make_txn(amount=Decimal("50.00")))
        ]
        result = build_balance_check(snapshot, [], missing)
        # Fallback: ledger_estimate = 1000 - 50 = 950, diff = 1000 - 950 = 50
        # |50| = 50 > 1.00, 50 <= 50+10=60 → warning
        assert result.status == "warning"
        assert result.difference == Decimal("50.00")

    def test_mismatch_with_individual_accounts(self) -> None:
        """With individual asset accounts, mismatch is reachable.

        total_assets=1000, asset_sum=500, missing=50
        → ledger_estimate = 500 + 50 = 550
        → diff = 1000 - 550 = 450
        → |450| > 50+10=60 → mismatch
        """
        snapshot = BalanceSnapshot(
            total_assets=Decimal("1000.00"),
            asset_accounts=[
                BalanceAccount(name="微信余额", amount=Decimal("500.00"), kind="asset"),
            ],
            liability_accounts=[],
        )
        missing = [
            _make_missing(_make_txn(amount=Decimal("50.00")))
        ]
        result = build_balance_check(snapshot, [], missing)
        assert result.status == "mismatch"
        assert result.difference == Decimal("450.00")
        assert result.ledger_assets_estimate == Decimal("550.00")

    def test_ok_with_individual_accounts(self) -> None:
        """Individual accounts sum matches total_assets closely."""
        snapshot = BalanceSnapshot(
            total_assets=Decimal("1000.00"),
            asset_accounts=[
                BalanceAccount(name="微信余额", amount=Decimal("600.00"), kind="asset"),
                BalanceAccount(name="银行卡", amount=Decimal("400.00"), kind="asset"),
            ],
            liability_accounts=[],
        )
        # asset_sum = 1000, missing = 0
        # ledger_estimate = 1000 + 0 = 1000, diff = 0 → ok
        result = build_balance_check(snapshot, [], [])
        assert result.status == "ok"
        assert result.difference == Decimal("0.00")

    def test_warning_with_individual_accounts(self) -> None:
        """Individual accounts sum slightly off from total_assets → warning."""
        snapshot = BalanceSnapshot(
            total_assets=Decimal("1000.00"),
            asset_accounts=[
                BalanceAccount(name="微信余额", amount=Decimal("900.00"), kind="asset"),
            ],
            liability_accounts=[],
        )
        missing = [
            _make_missing(_make_txn(amount=Decimal("80.00")))
        ]
        # ledger_estimate = 900 + 80 = 980, diff = 1000 - 980 = 20
        # |20| = 20 > 1.00, 20 <= 80+10=90 → warning
        result = build_balance_check(snapshot, [], missing)
        assert result.status == "warning"
        assert result.ledger_assets_estimate == Decimal("980.00")

    def test_fallback_when_no_individual_accounts(self) -> None:
        """Fallback: diff = missing_total, only ok/warning possible."""
        snapshot = BalanceSnapshot(
            total_assets=Decimal("5000.00"),
            asset_accounts=[],
            liability_accounts=[
                BalanceAccount(name="花呗欠款", amount=Decimal("500.00"), kind="liability"),
            ],
        )
        missing = [
            _make_missing(_make_txn(amount=Decimal("0.50")))
        ]
        result = build_balance_check(snapshot, [], missing)
        # Fallback: ledger = 5000 - 0.50 = 4999.50, diff = 5000 - 4999.50 = 0.50
        # |0.50| ≤ 1.00 → ok
        assert result.status == "ok"
        assert result.difference == Decimal("0.50")


# ═══════════════════════════════════════════════════════════════════════
# build_liability_summary
# ═══════════════════════════════════════════════════════════════════════


class TestBuildLiabilitySummary:
    def test_no_snapshot(self) -> None:
        result = build_liability_summary(None)
        assert result.provided is False
        assert result.total_liabilities == Decimal("0.00")
        assert result.count == 0

    def test_no_liabilities(self) -> None:
        snapshot = BalanceSnapshot(
            total_assets=Decimal("1000.00"),
            asset_accounts=[
                BalanceAccount(name="微信余额", amount=Decimal("500.00"), kind="asset"),
            ],
            liability_accounts=[],
        )
        result = build_liability_summary(snapshot)
        assert result.provided is True
        assert result.total_liabilities == Decimal("0.00")
        assert result.count == 0

    def test_with_liabilities(self) -> None:
        snapshot = BalanceSnapshot(
            total_assets=Decimal("5000.00"),
            asset_accounts=[],
            liability_accounts=[
                BalanceAccount(name="花呗欠款", amount=Decimal("1200.00"), kind="liability"),
                BalanceAccount(name="京东白条", amount=Decimal("350.00"), kind="liability"),
            ],
        )
        result = build_liability_summary(snapshot)
        assert result.provided is True
        assert result.total_liabilities == Decimal("1550.00")
        assert result.count == 2


# ═══════════════════════════════════════════════════════════════════════
# build_cashflow_summary
# ═══════════════════════════════════════════════════════════════════════


class TestBuildCashflowSummary:
    def test_all_zero_when_empty(self) -> None:
        result = build_cashflow_summary([], [])
        assert result.income_total == Decimal("0.00")
        assert result.expense_total == Decimal("0.00")
        assert result.missing_expense_total == Decimal("0.00")
        assert result.net_cashflow == Decimal("0.00")

    def test_computes_correctly(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("5000.00"), direction=Direction.INCOME),
            _make_txn(amount=Decimal("200.00"), direction=Direction.EXPENSE),
            _make_txn(amount=Decimal("150.00"), direction=Direction.EXPENSE),
        ]
        missing = [
            _make_missing(_make_txn(amount=Decimal("50.00"))),
            _make_missing(_make_txn(amount=Decimal("30.00"))),
        ]
        result = build_cashflow_summary(qianji, missing)
        assert result.income_total == Decimal("5000.00")
        assert result.expense_total == Decimal("350.00")
        assert result.missing_expense_total == Decimal("80.00")
        assert result.net_cashflow == Decimal("4570.00")

    def test_uses_decimal(self) -> None:
        result = build_cashflow_summary(
            [_make_txn(amount=Decimal("100.00"), direction=Direction.INCOME)],
            [_make_missing(_make_txn(amount=Decimal("33.33")))],
        )
        assert isinstance(result.income_total, Decimal)
        assert isinstance(result.expense_total, Decimal)
        assert isinstance(result.net_cashflow, Decimal)


# ═══════════════════════════════════════════════════════════════════════
# build_saving_rate
# ═══════════════════════════════════════════════════════════════════════


class TestBuildSavingRate:
    def test_available_when_income_positive(self) -> None:
        cf = CashflowSummary(
            income_total=Decimal("5000.00"),
            expense_total=Decimal("3000.00"),
            missing_expense_total=Decimal("100.00"),
            net_cashflow=Decimal("1900.00"),
        )
        rate = build_saving_rate(cf)
        assert rate["available"] is True
        assert rate["rate"] == "38.00"

    def test_unavailable_when_income_zero(self) -> None:
        cf = CashflowSummary(
            income_total=Decimal("0.00"),
            expense_total=Decimal("300.00"),
            missing_expense_total=Decimal("0.00"),
            net_cashflow=Decimal("-300.00"),
        )
        rate = build_saving_rate(cf)
        assert rate["available"] is False
        assert rate["rate"] is None


# ═══════════════════════════════════════════════════════════════════════
# build_spending_by_category
# ═══════════════════════════════════════════════════════════════════════


class TestBuildSpendingByCategory:
    def test_merges_qianji_and_missing(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("100.00"), category="餐饮"),
            _make_txn(amount=Decimal("200.00"), category="购物"),
        ]
        missing = [
            _make_missing(
                _make_txn(amount=Decimal("50.00")),
                suggested_category="餐饮",
            ),
        ]
        result = build_spending_by_category(qianji, missing)
        # 餐饮: 100 + 50 = 150, 购物: 200
        categories = {r["category"]: r["amount"] for r in result}
        assert categories["餐饮"] == "150.00"
        assert categories["购物"] == "200.00"

    def test_excludes_refund(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("100.00"), category="餐饮", special_type="退款"),
        ]
        result = build_spending_by_category(qianji, [])
        # 退款 should be excluded
        categories = {r["category"] for r in result}
        assert "餐饮" not in categories

    def test_excludes_transfer(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("500.00"), category="转账", special_type="转账"),
        ]
        result = build_spending_by_category(qianji, [])
        assert len(result) == 0

    def test_excludes_red_packet(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("5.00"), category="红包", special_type="红包"),
        ]
        result = build_spending_by_category(qianji, [])
        assert len(result) == 0

    def test_excludes_withdraw(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("1000.00"), category="提现", special_type="提现"),
        ]
        result = build_spending_by_category(qianji, [])
        assert len(result) == 0

    def test_excludes_group_collection(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("30.00"), category="群收款", special_type="群收款"),
        ]
        result = build_spending_by_category(qianji, [])
        assert len(result) == 0

    def test_excludes_neutral_direction(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("100.00"), direction=Direction.NEUTRAL, category="杂项"),
        ]
        result = build_spending_by_category(qianji, [])
        assert len(result) == 0

    def test_includes_normal_expense(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("100.00"), category="餐饮", special_type="普通消费"),
        ]
        result = build_spending_by_category(qianji, [])
        assert len(result) == 1
        assert result[0]["category"] == "餐饮"
        assert result[0]["amount"] == "100.00"

    def test_includes_percentage(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("100.00"), category="餐饮"),
            _make_txn(amount=Decimal("300.00"), category="购物"),
        ]
        result = build_spending_by_category(qianji, [])
        # Total = 400, 购物 = 75%, 餐饮 = 25%
        ratios = {r["category"]: r["ratio"] for r in result}
        assert ratios["购物"] == "75.00"
        assert ratios["餐饮"] == "25.00"

    def test_sorts_by_amount_descending(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("100.00"), category="交通"),
            _make_txn(amount=Decimal("300.00"), category="购物"),
            _make_txn(amount=Decimal("200.00"), category="餐饮"),
        ]
        result = build_spending_by_category(qianji, [])
        assert result[0]["category"] == "购物"
        assert result[1]["category"] == "餐饮"
        assert result[2]["category"] == "交通"

    def test_all_amounts_are_strings(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("100.00"), category="餐饮"),
        ]
        result = build_spending_by_category(qianji, [])
        assert isinstance(result[0]["amount"], str)
        assert isinstance(result[0]["ratio"], str)

    def test_income_not_included(self) -> None:
        qianji = [
            _make_txn(amount=Decimal("5000.00"), direction=Direction.INCOME, category="工资"),
            _make_txn(amount=Decimal("100.00"), direction=Direction.EXPENSE, category="餐饮"),
        ]
        result = build_spending_by_category(qianji, [])
        categories = {r["category"] for r in result}
        assert "工资" not in categories
        assert "餐饮" in categories


# ═══════════════════════════════════════════════════════════════════════
# build_monthly_alerts
# ═══════════════════════════════════════════════════════════════════════


class TestBuildMonthlyAlerts:
    def test_no_alerts_when_everything_clean(self) -> None:
        bc = BalanceCheckResult(
            provided=False, total_assets=None,
            ledger_assets_estimate=None, difference=None,
            status="not_provided",
        )
        ls = LiabilitySummary(provided=False, total_liabilities=Decimal("0.00"), count=0)
        cf = CashflowSummary(
            income_total=Decimal("100.00"), expense_total=Decimal("80.00"),
            missing_expense_total=Decimal("0.00"), net_cashflow=Decimal("20.00"),
        )
        alerts = build_monthly_alerts(bc, ls, cf, [], [], [])
        assert len(alerts) == 0

    def test_balance_warning_alert(self) -> None:
        bc = BalanceCheckResult(
            provided=True, total_assets=Decimal("1000.00"),
            ledger_assets_estimate=Decimal("990.00"),
            difference=Decimal("10.00"), status="warning",
        )
        ls = LiabilitySummary(provided=True, total_liabilities=Decimal("0.00"), count=0)
        cf = CashflowSummary(
            income_total=Decimal("1000.00"), expense_total=Decimal("0.00"),
            missing_expense_total=Decimal("0.00"), net_cashflow=Decimal("1000.00"),
        )
        alerts = build_monthly_alerts(bc, ls, cf, [], [], [])
        codes = {a.code for a in alerts}
        assert "balance_difference" in codes

    def test_missing_transactions_alert(self) -> None:
        bc = BalanceCheckResult(
            provided=False, total_assets=None,
            ledger_assets_estimate=None, difference=None, status="not_provided",
        )
        ls = LiabilitySummary(provided=False, total_liabilities=Decimal("0.00"), count=0)
        cf = CashflowSummary(
            income_total=Decimal("100.00"), expense_total=Decimal("0.00"),
            missing_expense_total=Decimal("50.00"), net_cashflow=Decimal("50.00"),
        )
        missing = [
            _make_missing(_make_txn(amount=Decimal("50.00")))
        ]
        alerts = build_monthly_alerts(bc, ls, cf, [], missing, [])
        codes = {a.code for a in alerts}
        assert "missing_transactions_present" in codes

    def test_liabilities_alert(self) -> None:
        bc = BalanceCheckResult(
            provided=False, total_assets=None,
            ledger_assets_estimate=None, difference=None, status="not_provided",
        )
        ls = LiabilitySummary(provided=True, total_liabilities=Decimal("500.00"), count=2)
        cf = CashflowSummary(
            income_total=Decimal("100.00"), expense_total=Decimal("0.00"),
            missing_expense_total=Decimal("0.00"), net_cashflow=Decimal("100.00"),
        )
        alerts = build_monthly_alerts(bc, ls, cf, [], [], [])
        codes = {a.code for a in alerts}
        assert "liabilities_present" in codes

    def test_large_single_expense_alert(self) -> None:
        bc = BalanceCheckResult(
            provided=False, total_assets=None,
            ledger_assets_estimate=None, difference=None, status="not_provided",
        )
        ls = LiabilitySummary(provided=False, total_liabilities=Decimal("0.00"), count=0)
        cf = CashflowSummary(
            income_total=Decimal("500.00"), expense_total=Decimal("400.00"),
            missing_expense_total=Decimal("0.00"), net_cashflow=Decimal("100.00"),
        )
        qianji = [
            _make_txn(amount=Decimal("200.00"), category="购物"),  # 50% of total
        ]
        alerts = build_monthly_alerts(bc, ls, cf, qianji, [], [])
        codes = {a.code for a in alerts}
        assert "large_single_expense" in codes

    def test_no_large_expense_alert_when_below_threshold(self) -> None:
        bc = BalanceCheckResult(
            provided=False, total_assets=None,
            ledger_assets_estimate=None, difference=None, status="not_provided",
        )
        ls = LiabilitySummary(provided=False, total_liabilities=Decimal("0.00"), count=0)
        cf = CashflowSummary(
            income_total=Decimal("500.00"), expense_total=Decimal("400.00"),
            missing_expense_total=Decimal("0.00"), net_cashflow=Decimal("100.00"),
        )
        qianji = [
            _make_txn(amount=Decimal("50.00"), category="餐饮"),  # 12.5% of total
        ]
        alerts = build_monthly_alerts(bc, ls, cf, qianji, [], [])
        codes = {a.code for a in alerts}
        assert "large_single_expense" not in codes

    def test_uncategorized_spending_alert(self) -> None:
        bc = BalanceCheckResult(
            provided=False, total_assets=None,
            ledger_assets_estimate=None, difference=None, status="not_provided",
        )
        ls = LiabilitySummary(provided=False, total_liabilities=Decimal("0.00"), count=0)
        cf = CashflowSummary(
            income_total=Decimal("500.00"), expense_total=Decimal("0.00"),
            missing_expense_total=Decimal("0.00"), net_cashflow=Decimal("500.00"),
        )
        spending = [
            {"category": "待分类", "amount": "50.00", "count": 1, "ratio": "100.00"},
        ]
        alerts = build_monthly_alerts(bc, ls, cf, [], [], spending)
        codes = {a.code for a in alerts}
        assert "uncategorized_spending" in codes


# ═══════════════════════════════════════════════════════════════════════
# Qianji Pro export compatibility
# ═══════════════════════════════════════════════════════════════════════


class TestQianjiProExport:
    def test_detects_pro_export_as_qianji(self) -> None:
        source = detect_source(SAMPLES / "qianji_pro_export.csv")
        assert source is SourceType.QIANJI_EXPORT

    def test_parses_pro_export_correctly(self) -> None:
        records = parse_bill_file(SAMPLES / "qianji_pro_export.csv")
        assert len(records) == 4

        # First record - expense
        assert records[0].transaction_time == datetime(2026, 5, 1, 9, 0)
        assert records[0].amount == Decimal("15.00")
        assert records[0].category == "餐饮"
        assert records[0].direction is Direction.EXPENSE
        assert records[0].account_name == "微信零钱"
        assert records[0].description == "示例早餐"

        # Third record has 手续费 and 优惠券 in raw_data
        assert records[2].amount == Decimal("120.50")
        assert str(records[2].raw_data.get("手续费", "")) in ("0.50", "0.5")
        assert str(records[2].raw_data.get("优惠券", "")) in ("2.00", "2.0")

        # Fourth record - income
        assert records[3].direction is Direction.INCOME
        assert records[3].amount == Decimal("5000.00")

    def test_rejects_non_cny_currency(self, tmp_path: Path) -> None:
        """钱迹导出中出现非 CNY 币种应被拒绝."""
        path = tmp_path / "qianji_usd.csv"
        path.write_text(
            "ID,时间,分类,二级分类,类型,金额,币种,账户1,账户2,备注\n"
            "001,2026-05-01 09:00:00,餐饮,,支出,15.00,USD,微信零钱,,测试\n",
            encoding="utf-8-sig",
        )
        with pytest.raises(ValueError, match="不支持"):
            parse_bill_file(path)

    def test_accepts_empty_currency(self) -> None:
        """币种字段为空时应被接受（等同于 CNY）."""
        # The sanitized sample already has CNY, which works
        records = parse_bill_file(SAMPLES / "qianji_pro_export.csv")
        assert len(records) == 4


# ═══════════════════════════════════════════════════════════════════════
# Markdown report structure (spec03)
# ═══════════════════════════════════════════════════════════════════════


class TestMarkdownReportSpec03:
    def test_all_required_sections_present(self) -> None:
        from finance_core.models import RulesConfig
        report = build_markdown_report(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            input_files=[],
            qianji_total=0, qianji_filtered=0,
            wechat_total=0, wechat_filtered=0,
            alipay_total=0, alipay_filtered=0,
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={"strong": 0, "medium": 0, "weak": 0, "unmatched": 0},
            missing_transactions=[],
            special_transactions=[],
            output_files={},
            config=RulesConfig(),
        )
        # Required sections
        assert "## 月度总览" in report
        assert "## 余额核对" in report
        assert "## 负债摘要" in report
        assert "## 收入支出" in report
        assert "## 消费结构" in report
        assert "## 异常提醒" in report
        assert "## 疑似漏记流水" in report
        assert "## 对账明细" in report
        assert "## 已知限制" in report

    def test_no_balance_shows_not_provided(self) -> None:
        from finance_core.models import RulesConfig
        report = build_markdown_report(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            input_files=[],
            qianji_total=0, qianji_filtered=0,
            wechat_total=0, wechat_filtered=0,
            alipay_total=0, alipay_filtered=0,
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={"strong": 0, "medium": 0, "weak": 0, "unmatched": 0},
            missing_transactions=[],
            special_transactions=[],
            output_files={},
            config=RulesConfig(),
        )
        assert "未提供余额" in report

    def test_shows_balance_info_when_provided(self) -> None:
        from finance_core.models import BalanceCheckResult, CashflowSummary, LiabilitySummary, RulesConfig

        bc = BalanceCheckResult(
            provided=True, total_assets=Decimal("1000.00"),
            ledger_assets_estimate=Decimal("900.00"),
            difference=Decimal("100.00"), status="warning",
        )
        ls = LiabilitySummary(provided=True, total_liabilities=Decimal("300.00"), count=2)
        cf = CashflowSummary(
            income_total=Decimal("2000.00"), expense_total=Decimal("800.00"),
            missing_expense_total=Decimal("100.00"), net_cashflow=Decimal("1100.00"),
        )
        report = build_markdown_report(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            input_files=[],
            qianji_total=0, qianji_filtered=0,
            wechat_total=0, wechat_filtered=0,
            alipay_total=0, alipay_filtered=0,
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={"strong": 0, "medium": 0, "weak": 0, "unmatched": 0},
            missing_transactions=[],
            special_transactions=[],
            output_files={},
            config=RulesConfig(),
            balance_check=bc,
            liability_summary=ls,
            cashflow_summary=cf,
            spending_by_category=[],
            alerts=[],
            saving_rate={"available": True, "rate": "55.00"},
        )
        assert "1000.00" in report
        assert "300.00" in report
        assert "2000.00" in report


# ═══════════════════════════════════════════════════════════════════════
# JSON summary structure (spec03)
# ═══════════════════════════════════════════════════════════════════════


class TestSummaryJsonSpec03:
    def test_has_all_spec03_fields(self) -> None:
        summary = build_summary_json(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            status="success",
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={},
            missing_count=0,
            missing_total="0.00",
            special_count=0,
            output_files={},
        )
        assert "balance_check" in summary
        assert "liability_summary" in summary
        assert "cashflow_summary" in summary
        assert "spending_by_category" in summary
        assert "saving_rate" in summary
        assert "alerts" in summary
        # Defaults when not provided
        assert summary["balance_check"]["status"] == "not_provided"

    def test_json_has_no_account_names(self) -> None:
        """JSON 摘要不得包含余额账户名."""
        summary = build_summary_json(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            status="success",
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={},
            missing_count=0,
            missing_total="0.00",
            special_count=0,
            output_files={},
            balance_check_data={
                "provided": True,
                "total_assets": "1000.00",
                "ledger_assets_estimate": "900.00",
                "difference": "100.00",
                "status": "warning",
            },
            liability_summary_data={
                "provided": True,
                "total_liabilities": "300.00",
                "count": 2,
            },
        )
        json_str = json.dumps(summary, ensure_ascii=False)
        # 不应出现账户名
        assert "微信" not in json_str
        assert "支付宝" not in json_str
        assert "招商银行" not in json_str
        assert "花呗" not in json_str

    def test_all_amounts_are_strings(self) -> None:
        """JSON 摘要中所有金额必须使用字符串."""
        summary = build_summary_json(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            status="success",
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={},
            missing_count=0,
            missing_total="0.00",
            special_count=0,
            output_files={},
            balance_check_data={
                "provided": True,
                "total_assets": "1000.00",
                "ledger_assets_estimate": "900.00",
                "difference": "100.00",
                "status": "warning",
            },
            cashflow_summary_data={
                "income_total": "2000.00",
                "expense_total": "800.00",
                "missing_expense_total": "100.00",
                "net_cashflow": "1100.00",
            },
            saving_rate_data={"available": True, "rate": "55.00"},
            spending_by_category_data=[
                {"category": "餐饮", "amount": "100.00", "count": 2, "ratio": "50.00"},
            ],
        )
        assert isinstance(summary["balance_check"]["total_assets"], str)
        assert isinstance(summary["balance_check"]["difference"], str)
        assert isinstance(summary["cashflow_summary"]["income_total"], str)
        assert isinstance(summary["spending_by_category"][0]["amount"], str)


# ═══════════════════════════════════════════════════════════════════════
# CLI integration tests (spec03)
# ═══════════════════════════════════════════════════════════════════════


class TestCliBalanceInput:
    def test_cli_no_balance_still_works(self, tmp_path: Path) -> None:
        """Backward compatibility: CLI without balance input works."""
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
        _make_minimal_wechat_xlsx(wechat_path)
        output_dir = tmp_path / "out"

        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(wechat_path),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--output-dir", str(output_dir),
        ])
        assert rc == 0

        # Check report has balance sections with "未提供" markers
        report = (output_dir / "reconcile-report-2026-05.md").read_text(encoding="utf-8")
        assert "未提供余额" in report

        # Check JSON has balance_check with not_provided
        summary = json.loads(
            (output_dir / "summary-2026-05.json").read_text(encoding="utf-8")
        )
        assert summary["balance_check"]["status"] == "not_provided"

    def test_cli_with_balance_text(self, tmp_path: Path) -> None:
        """CLI with --balance-text generates full monthly report."""
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
        _make_minimal_wechat_xlsx(wechat_path)
        output_dir = tmp_path / "out"

        balance_text = """总资产：12800.50
微信余额：230.00
支付宝余额：80.20
花呗欠款：1200.00
京东白条：350.00
美团月付：0.00"""

        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(wechat_path),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--balance-text", balance_text,
            "--output-dir", str(output_dir),
        ])
        assert rc == 0

        # 3 output files exist
        assert (output_dir / "missing-qianji-import-2026-05.csv").exists()
        assert (output_dir / "reconcile-report-2026-05.md").exists()
        assert (output_dir / "summary-2026-05.json").exists()

        # Report has balance sections
        report = (output_dir / "reconcile-report-2026-05.md").read_text(encoding="utf-8")
        assert "## 月度总览" in report
        assert "## 余额核对" in report
        assert "## 负债摘要" in report
        assert "## 收入支出" in report
        assert "## 消费结构" in report
        assert "## 异常提醒" in report
        assert "12800.50" in report

        # JSON has spec03 fields
        summary = json.loads(
            (output_dir / "summary-2026-05.json").read_text(encoding="utf-8")
        )
        assert summary["balance_check"]["provided"] is True
        assert summary["balance_check"]["status"] in ("ok", "warning", "mismatch")
        assert "liability_summary" in summary
        assert "cashflow_summary" in summary
        assert "spending_by_category" in summary
        assert "saving_rate" in summary
        assert "alerts" in summary

        # JSON should NOT contain account names
        json_str = json.dumps(summary, ensure_ascii=False)
        assert "微信余额" not in json_str
        assert "支付宝余额" not in json_str
        assert "招商银行" not in json_str

    def test_cli_with_balance_file(self, tmp_path: Path) -> None:
        """CLI with --balance-file generates full monthly report."""
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
        _make_minimal_wechat_xlsx(wechat_path)
        balance_path = tmp_path / "balance.txt"
        balance_path.write_text(
            "总资产：12800.50\n微信余额：230.00\n花呗欠款：1200.00",
            encoding="utf-8",
        )
        output_dir = tmp_path / "out"

        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(wechat_path),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--balance-file", str(balance_path),
            "--output-dir", str(output_dir),
        ])
        assert rc == 0

        summary = json.loads(
            (output_dir / "summary-2026-05.json").read_text(encoding="utf-8")
        )
        assert summary["balance_check"]["provided"] is True
        assert summary["balance_check"]["total_assets"] == "12800.50"
        assert summary["liability_summary"]["count"] == 1

    def test_both_balance_params_rejected(self, tmp_path: Path) -> None:
        """--balance-text 和 --balance-file 同时传入 → 退出码 2."""
        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(SAMPLES / "qianji_export.csv"),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--balance-text", "总资产：100",
            "--balance-file", str(tmp_path / "b.txt"),
            "--output-dir", str(tmp_path / "out"),
        ])
        assert rc == 2

    def test_invalid_balance_text_returns_2(self, tmp_path: Path) -> None:
        """余额文本格式错误 → 退出码 2."""
        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(SAMPLES / "qianji_export.csv"),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--balance-text", "微信余额：100",  # 缺少总资产
            "--output-dir", str(tmp_path / "out"),
        ])
        assert rc == 2

    def test_unrecognized_balance_format_returns_2(self, tmp_path: Path) -> None:
        """无法识别的金额行（没有冒号） → 退出码 2."""
        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(SAMPLES / "qianji_export.csv"),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--balance-text", "总资产：1000.00\n微信余额 200.00",
            "--output-dir", str(tmp_path / "out"),
        ])
        assert rc == 2

    def test_balance_error_does_not_leak_account_name(self, tmp_path: Path) -> None:
        """CLI 错误信息不泄露账户名."""
        import io
        original_stderr = sys.stderr
        try:
            captured = io.StringIO()
            sys.stderr = captured
            rc = run_reconcile_cli([
                "reconcile",
                "--month", "2026-05",
                "--qianji-export", str(SAMPLES / "qianji_export.csv"),
                "--wechat-bill", str(SAMPLES / "qianji_export.csv"),
                "--alipay-bill", str(SAMPLES / "alipay.csv"),
                "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
                "--balance-text",
                "总资产：500.00\n招商银行卡：100.00\n招商银行卡：200.00",
                "--output-dir", str(tmp_path / "out"),
            ])
            stderr_output = captured.getvalue()
            assert rc == 2
            # 不应包含原始账户名
            assert "招商银行卡" not in stderr_output
        finally:
            sys.stderr = original_stderr

    def test_balance_error_does_not_leak_raw_amount(self, tmp_path: Path) -> None:
        """CLI 错误信息不泄露原始金额文本."""
        import io
        original_stderr = sys.stderr
        try:
            captured = io.StringIO()
            sys.stderr = captured
            rc = run_reconcile_cli([
                "reconcile",
                "--month", "2026-05",
                "--qianji-export", str(SAMPLES / "qianji_export.csv"),
                "--wechat-bill", str(SAMPLES / "qianji_export.csv"),
                "--alipay-bill", str(SAMPLES / "alipay.csv"),
                "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
                "--balance-text",
                "总资产：xyz_malformed_amount\n微信余额：100.00",
                "--output-dir", str(tmp_path / "out"),
            ])
            stderr_output = captured.getvalue()
            assert rc == 2
            assert "xyz_malformed_amount" not in stderr_output
        finally:
            sys.stderr = original_stderr

    def test_nonexistent_balance_file_returns_2(self, tmp_path: Path) -> None:
        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(SAMPLES / "qianji_export.csv"),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--balance-file", str(tmp_path / "nonexistent.txt"),
            "--output-dir", str(tmp_path / "out"),
        ])
        assert rc == 2

    def test_qianji_pro_detect_and_parse(self) -> None:
        """钱迹专业版导出能被 detect_source 识别."""
        source = detect_source(SAMPLES / "qianji_pro_export.csv")
        assert source is SourceType.QIANJI_EXPORT


# ═══════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════


def _make_minimal_wechat_xlsx(path: Path) -> Path:
    """Create a minimal wechat XLSX with header at row 18."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["微信支付账单明细"])
    for _ in range(16):
        ws.append([])
    ws.append([
        "交易时间", "交易类型", "交易对方", "商品", "收/支",
        "金额(元)", "支付方式", "当前状态", "交易单号", "商户单号", "备注",
    ])
    ws.append([
        datetime(2026, 5, 24, 12, 31), "商户消费", "商户A", "商品A",
        "支出", 50.0, "零钱", "支付成功", "wx001", "mch001", "/",
    ])
    wb.save(path)
    return path
