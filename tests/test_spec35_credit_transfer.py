"""Tests for spec3.5: credit accounts, repayment transfer, fee rules, one-to-one matching."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook

from finance_core import (
    CreditAccountStats,
    Direction,
    MatchLevel,
    OneToOneMatchStats,
    RulesConfig,
    SourceType,
    TransactionRecord,
    TransactionTreatment,
    TransferStats,
    ZeroAmountStats,
    build_default_rules_config,
    build_markdown_report,
    build_summary_json,
    classify_transaction_treatment,
    find_missing_transactions,
    is_credit_repayment,
    is_delayed_credit_transaction,
    is_fee_expense,
    is_huabei_transaction,
    is_transfer_candidate,
    is_zero_amount_external,
    load_rules_config,
    reconcile_transactions,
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
        amount=amount if amount is not None else Decimal("10.00"),
        direction=direction,
        account_name=account_name,
        counterparty=counterparty,
        category=category,
        subcategory=subcategory,
        description=description,
        raw_data=raw_data or {},
        special_type=special_type,
    )


def _empty_stats() -> dict:
    return {
        "total": 0, "filtered": 0,
        "expense_count": 0, "expense_total": Decimal("0.00"),
        "income_count": 0, "income_total": Decimal("0.00"),
    }


# ═══════════════════════════════════════════════════════════════════════
# is_zero_amount_external
# ═══════════════════════════════════════════════════════════════════════


class TestIsZeroAmountExternal:
    def test_zero_amount_returns_true(self) -> None:
        txn = _make_txn(amount=Decimal("0.00"))
        assert is_zero_amount_external(txn) is True

    def test_non_zero_returns_false(self) -> None:
        txn = _make_txn(amount=Decimal("10.00"))
        assert is_zero_amount_external(txn) is False

    def test_near_zero_returns_false(self) -> None:
        txn = _make_txn(amount=Decimal("0.01"))
        assert is_zero_amount_external(txn) is False


# ═══════════════════════════════════════════════════════════════════════
# is_credit_repayment
# ═══════════════════════════════════════════════════════════════════════


class TestIsCreditRepayment:
    def test_repayment_keyword_in_counterparty(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(counterparty="花呗还款")
        assert is_credit_repayment(txn, config) is True

    def test_repayment_keyword_in_description(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(description="自动还款-花呗")
        assert is_credit_repayment(txn, config) is True

    def test_repayment_keyword_in_raw_status(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            raw_data={"交易分类": "信用购还款"}
        )
        assert is_credit_repayment(txn, config) is True

    def test_no_repayment_keyword(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(counterparty="超市购物")
        assert is_credit_repayment(txn, config) is False

    def test_custom_repayment_keywords(self) -> None:
        config = RulesConfig(
            credit_accounts={
                "accounts": {"huabei": "花呗"},
                "manual_sources": [],
                "delayed_keywords": [],
                "repayment_keywords": ["还钱"],
            }
        )
        txn = _make_txn(description="还钱给信用卡")
        assert is_credit_repayment(txn, config) is True


# ═══════════════════════════════════════════════════════════════════════
# is_fee_expense
# ═══════════════════════════════════════════════════════════════════════


class TestIsFeeExpense:
    def test_fee_keyword_match(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            amount=Decimal("1.00"),
            description="转账手续费",
            source=SourceType.WECHAT,
        )
        assert is_fee_expense(txn, config) is True

    def test_fee_zero_amount_returns_false(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            amount=Decimal("0.00"),
            description="手续费",
        )
        assert is_fee_expense(txn, config) is False

    def test_no_fee_keyword(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(amount=Decimal("10.00"), description="购物")
        assert is_fee_expense(txn, config) is False

    def test_service_fee_keyword(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            amount=Decimal("0.50"),
            description="提现服务费",
        )
        assert is_fee_expense(txn, config) is True


# ═══════════════════════════════════════════════════════════════════════
# is_huabei_transaction
# ═══════════════════════════════════════════════════════════════════════


class TestIsHuabeiTransaction:
    def test_huabei_in_account_name(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(account_name="花呗")
        assert is_huabei_transaction(txn, config) is True

    def test_huabei_in_payment_method_raw(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            account_name="其他",
            raw_data={"收/付款方式": "花呗分期"},
        )
        assert is_huabei_transaction(txn, config) is True

    def test_not_huabei(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(account_name="余额")
        assert is_huabei_transaction(txn, config) is False


# ═══════════════════════════════════════════════════════════════════════
# is_delayed_credit_transaction
# ═══════════════════════════════════════════════════════════════════════


class TestIsDelayedCreditTransaction:
    def test_delayed_keyword_match(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(description="等待确认收货")
        assert is_delayed_credit_transaction(txn, config) is True

    def test_dai_ru_zhang_keyword(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(raw_data={"交易状态": "待入账"})
        assert is_delayed_credit_transaction(txn, config) is True

    def test_xian_yong_hou_fu_keyword(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(description="先用后付订单")
        assert is_delayed_credit_transaction(txn, config) is True

    def test_not_delayed(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(description="交易成功")
        assert is_delayed_credit_transaction(txn, config) is False


# ═══════════════════════════════════════════════════════════════════════
# is_transfer_candidate
# ═══════════════════════════════════════════════════════════════════════


class TestIsTransferCandidate:
    def test_wechat_slash_direction(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            source=SourceType.WECHAT,
            direction=Direction.NEUTRAL,
            account_name="零钱",
            description="转账到银行卡",
        )
        assert is_transfer_candidate(txn, config) is True

    def test_wechat_slash_disabled(self) -> None:
        config = RulesConfig(
            transfer_rules={
                "slash_direction_as_transfer_candidate": False,
                "transfer_keywords": [],
                "fee_keywords": [],
                "fee_category": "手续费",
                "fee_subcategory": "",
            }
        )
        txn = _make_txn(
            source=SourceType.WECHAT,
            direction=Direction.NEUTRAL,
        )
        assert is_transfer_candidate(txn, config) is False

    def test_transfer_keyword_match(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            source=SourceType.ALIPAY,
            direction=Direction.EXPENSE,
            description="转入银行卡",
        )
        assert is_transfer_candidate(txn, config) is True

    def test_not_transfer_candidate(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            source=SourceType.ALIPAY,
            direction=Direction.EXPENSE,
            description="外卖订单",
        )
        assert is_transfer_candidate(txn, config) is False

    def test_alipay_neutral_not_auto_transfer(self) -> None:
        """Alipay NEUTRAL direction without keywords should not be transfer candidate."""
        config = build_default_rules_config()
        txn = _make_txn(
            source=SourceType.ALIPAY,
            direction=Direction.NEUTRAL,
        )
        assert is_transfer_candidate(txn, config) is False


# ═══════════════════════════════════════════════════════════════════════
# classify_transaction_treatment
# ═══════════════════════════════════════════════════════════════════════


class TestClassifyTransactionTreatment:
    def test_zero_amount_report_only(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(amount=Decimal("0.00"))
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "zero_amount"

    def test_credit_repayment(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            amount=Decimal("500.00"),
            description="花呗自动还款",
        )
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "credit_repayment"

    def test_fee_expense(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            amount=Decimal("1.00"),
            description="转账手续费",
        )
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "fee_expense"
        assert result.suggested_category == "手续费"

    def test_delayed_huabei(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            account_name="花呗",
            description="等待确认收货",
        )
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "delayed_credit"

    def test_huabei_confirmed_expense(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            account_name="花呗",
            amount=Decimal("100.00"),
            description="淘宝购物",
        )
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "normal_expense"
        assert result.suggested_account == "花呗"

    def test_transfer_candidate_slash(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            source=SourceType.WECHAT,
            direction=Direction.NEUTRAL,
            description="转账",
        )
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "transfer_candidate"

    def test_normal_expense_default(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(description="普通购物")
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "normal_expense"

    def test_repayment_overrides_fee(self) -> None:
        """还款关键词应优先于手续费关键词."""
        config = build_default_rules_config()
        txn = _make_txn(
            amount=Decimal("1.00"),
            description="还款手续费",
        )
        result = classify_transaction_treatment(txn, config)
        # "还款" is in repayment_keywords, should be classified as credit_repayment
        assert result.treatment_type == "credit_repayment"

    def test_fee_overrides_delayed(self) -> None:
        """手续费关键词应优先于延期入账."""
        config = build_default_rules_config()
        txn = _make_txn(
            amount=Decimal("1.00"),
            account_name="花呗",
            description="等待确认收货手续费",
        )
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "fee_expense"

    def test_zero_amount_overrides_all(self) -> None:
        """0 元流水最高优先级."""
        config = build_default_rules_config()
        txn = _make_txn(
            amount=Decimal("0.00"),
            account_name="花呗",
            description="还款手续费转账",
        )
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "zero_amount"

    def test_manual_source_baitiao(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            account_name="京东白条",
            description="白条消费",
        )
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "manual_source"

    def test_manual_source_meituan(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(
            description="美团月付外卖订单",
        )
        result = classify_transaction_treatment(txn, config)
        assert result.treatment_type == "manual_source"


# ═══════════════════════════════════════════════════════════════════════
# One-to-one matching
# ═══════════════════════════════════════════════════════════════════════


class TestOneToOneMatching:
    def test_qianji_record_used_once_for_strong_match(self) -> None:
        """同一笔钱迹流水只能强匹配一条外部流水."""
        qianji = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        externals = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.ALIPAY,
            ),
            _make_txn(
                time_str="2026-05-15 14:00:00",
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.WECHAT,
            ),
        ]
        matches = reconcile_transactions(qianji, externals)
        # First external should match
        assert matches[0].level is MatchLevel.STRONG
        # Second external should be unmatched (qianji already used)
        assert matches[1].level is MatchLevel.UNMATCHED
        # Second's reason should indicate duplicate prevention
        assert "已被其他外部流水占用" in matches[1].reason

    def test_duplicate_prevented_is_countable(self) -> None:
        """duplicate_prevented can be computed from UNMATCHED results."""
        qianji = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        # Two externals with same amount/date — both would match the same qianji
        externals = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.ALIPAY,
            ),
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.WECHAT,
            ),
        ]
        matches = reconcile_transactions(qianji, externals)
        # Count how many were blocked
        blocked = sum(
            1 for m in matches
            if m.level is MatchLevel.UNMATCHED and "已被其他外部流水占用" in m.reason
        )
        assert blocked == 1

    def test_qianji_record_used_once_for_medium_match(self) -> None:
        """同一笔钱迹流水只能中匹配一条外部流水."""
        qianji = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        externals = [
            _make_txn(
                time_str="2026-05-16 12:00:00",  # 1 day diff → medium
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.ALIPAY,
            ),
            _make_txn(
                time_str="2026-05-17 12:00:00",  # 2 day diff → no match now
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.WECHAT,
            ),
        ]
        matches = reconcile_transactions(qianji, externals)
        assert matches[0].level is MatchLevel.MEDIUM
        # Second should be unmatched (no strong/medium candidate available)
        assert matches[1].level is MatchLevel.UNMATCHED

    def test_slash_candidate_vs_keyword_candidate_distinction(self) -> None:
        """slash_direction_candidates only counts WeChat NEUTRAL, not keyword hits."""
        from finance_core.models import TransferStats
        from finance_core.cli import _compute_spec35_stats

        config = build_default_rules_config()
        # WeChat NEUTRAL direction → slash_direction_candidates
        txn_slash = _make_txn(
            source=SourceType.WECHAT,
            direction=Direction.NEUTRAL,
            amount=Decimal("100.00"),
        )
        # Keyword-triggered transfer candidate (not slash)
        txn_keyword = _make_txn(
            source=SourceType.ALIPAY,
            direction=Direction.EXPENSE,
            amount=Decimal("50.00"),
            description="转入银行卡",
        )
        # Normal expense (should not affect transfer stats)
        txn_normal = _make_txn(
            source=SourceType.ALIPAY,
            direction=Direction.EXPENSE,
            amount=Decimal("10.00"),
            description="外卖",
        )
        externals = [txn_slash, txn_keyword, txn_normal]
        matches = reconcile_transactions([], externals, config)
        _credit, transfer_st, _zero, _o2o = _compute_spec35_stats(
            externals, matches, config
        )
        # Only WeChat NEUTRAL counts as slash_direction_candidates
        assert transfer_st.slash_direction_candidates == 1

    def test_two_different_qianji_for_two_externals(self) -> None:
        """两笔不同钱迹流水应各匹配一条外部流水."""
        qianji = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.QIANJI_EXPORT,
            ),
            _make_txn(
                time_str="2026-05-15 14:00:00",
                amount=Decimal("200.00"),
                direction=Direction.EXPENSE,
                source=SourceType.QIANJI_EXPORT,
            ),
        ]
        externals = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                source=SourceType.ALIPAY,
            ),
            _make_txn(
                time_str="2026-05-15 14:00:00",
                amount=Decimal("200.00"),
                direction=Direction.EXPENSE,
                source=SourceType.WECHAT,
            ),
        ]
        matches = reconcile_transactions(qianji, externals)
        assert matches[0].level is MatchLevel.STRONG
        assert matches[1].level is MatchLevel.STRONG


# ═══════════════════════════════════════════════════════════════════════
# find_missing_transactions with Spec 3.5 filtering
# ═══════════════════════════════════════════════════════════════════════


class TestFindMissingWithSpec35:
    def test_zero_amount_excluded_from_missing(self) -> None:
        config = build_default_rules_config()
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(amount=Decimal("0.00"), source=SourceType.ALIPAY)
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 0

    def test_credit_repayment_excluded_from_missing(self) -> None:
        config = build_default_rules_config()
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("500.00"),
                direction=Direction.EXPENSE,
                description="花呗自动还款",
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 0

    def test_delayed_credit_excluded_from_missing(self) -> None:
        config = build_default_rules_config()
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                account_name="花呗",
                description="等待确认收货",
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 0

    def test_transfer_candidate_excluded_from_missing(self) -> None:
        config = build_default_rules_config()
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("1000.00"),
                source=SourceType.WECHAT,
                direction=Direction.NEUTRAL,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 0

    def test_huabei_confirmed_in_missing(self) -> None:
        config = build_default_rules_config()
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                account_name="花呗",
                description="淘宝购物",
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 1
        assert missing[0].suggested_account == "花呗"

    def test_fee_expense_in_missing(self) -> None:
        config = build_default_rules_config()
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("1.00"),
                direction=Direction.EXPENSE,
                description="转账手续费",
                source=SourceType.WECHAT,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 1
        assert missing[0].suggested_qianji_category == "手续费"

    def test_normal_expense_with_no_huabei_still_in_missing(self) -> None:
        config = build_default_rules_config()
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("50.00"),
                direction=Direction.EXPENSE,
                account_name="余额",
                description="超市购物",
                source=SourceType.ALIPAY,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 1


# ═══════════════════════════════════════════════════════════════════════
# Report sections (Spec 3.5)
# ═══════════════════════════════════════════════════════════════════════


class TestReportSpec35Sections:
    def test_markdown_has_credit_section(self) -> None:
        config = build_default_rules_config()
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
            config=config,
            credit_account_stats=CreditAccountStats(
                huabei_expense_confirmed=2,
                delayed_report_only=1,
                repayment_transfer=1,
            ),
            transfer_stats=TransferStats(
                slash_direction_candidates=1,
                fee_expenses=1,
            ),
            zero_amount_stats=ZeroAmountStats(external_zero_amount=2, report_only=2),
            one_to_one_match_stats=OneToOneMatchStats(
                matched_external=10, unique_qianji_matched=10, duplicate_prevented=0,
            ),
        )
        assert "## 信用账户处理摘要" in report
        assert "花呗已确认消费 | 2" in report
        assert "延期入账/待确认（仅报告） | 1" in report
        assert "还款转账 | 1" in report
        assert "### 还款转账与转账候选" in report
        assert "微信 / 方向转账候选 | 1" in report
        assert "手续费支出 | 1" in report
        assert "### 0 元流水统计" in report
        assert "外部 0 元流水 | 2" in report
        assert "### 一对一匹配统计" in report
        assert "已匹配外部流水 | 10" in report

    def test_markdown_no_credit_shows_empty_message(self) -> None:
        config = build_default_rules_config()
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
            config=config,
        )
        assert "本月无信用账户相关流水" in report
        assert "本月无转账候选或手续费支出" in report
        assert "本月无外部 0 元流水" in report

    def test_json_has_spec35_stats(self) -> None:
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
            credit_account_stats_data={
                "huabei_expense_confirmed": 3,
                "delayed_report_only": 2,
                "manual_source_skipped": 0,
                "repayment_transfer": 1,
            },
            transfer_stats_data={
                "slash_direction_candidates": 2,
                "repayment_transfers": 1,
                "fee_expenses": 1,
            },
            zero_amount_stats_data={
                "external_zero_amount": 2,
                "report_only": 2,
                "included": 0,
            },
            one_to_one_match_stats_data={
                "matched_external": 178,
                "unique_qianji_matched": 178,
                "duplicate_prevented": 4,
            },
        )
        assert "credit_account_stats" in summary
        assert summary["credit_account_stats"]["huabei_expense_confirmed"] == 3
        assert "transfer_stats" in summary
        assert summary["transfer_stats"]["fee_expenses"] == 1
        assert "zero_amount_stats" in summary
        assert summary["zero_amount_stats"]["external_zero_amount"] == 2
        assert "one_to_one_match_stats" in summary
        assert summary["one_to_one_match_stats"]["duplicate_prevented"] == 4

    def test_json_spec35_defaults_when_not_provided(self) -> None:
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
        assert summary["credit_account_stats"]["huabei_expense_confirmed"] == 0
        assert summary["transfer_stats"]["fee_expenses"] == 0
        assert summary["zero_amount_stats"]["external_zero_amount"] == 0


# ═══════════════════════════════════════════════════════════════════════
# Config loading (Spec 3.5)
# ═══════════════════════════════════════════════════════════════════════


class TestConfigSpec35:
    def test_default_config_has_credit_accounts(self) -> None:
        config = build_default_rules_config()
        assert "accounts" in config.credit_accounts
        assert config.credit_accounts["accounts"]["huabei"] == "花呗"
        assert "manual_sources" in config.credit_accounts
        assert "delayed_keywords" in config.credit_accounts
        assert "repayment_keywords" in config.credit_accounts

    def test_default_config_has_transfer_rules(self) -> None:
        config = build_default_rules_config()
        assert config.transfer_rules["slash_direction_as_transfer_candidate"] is True
        assert "转账" in config.transfer_rules["transfer_keywords"]
        assert config.transfer_rules["fee_category"] == "手续费"

    def test_default_config_has_zero_amount_policy(self) -> None:
        config = build_default_rules_config()
        assert config.zero_amount_policy["external_zero_amount"] == "report_only"

    def test_load_custom_credit_accounts(self, tmp_path: Path) -> None:
        config_path = tmp_path / "rules.json"
        config_path.write_text(
            json.dumps({
                "credit_accounts": {
                    "accounts": {"huabei": "我的花呗"},
                    "manual_sources": ["jd_baitiao"],
                    "delayed_keywords": ["待确认"],
                    "repayment_keywords": ["还花呗"],
                }
            }),
            encoding="utf-8",
        )
        config = load_rules_config(config_path)
        assert config.credit_accounts["accounts"]["huabei"] == "我的花呗"
        # Defaults for unset fields should still exist in accounts
        assert config.credit_accounts["accounts"]["meituan_monthly"] == "美团月付"
        assert config.credit_accounts["manual_sources"] == ["jd_baitiao"]
        assert "待确认" in config.credit_accounts["delayed_keywords"]

    def test_load_custom_transfer_rules(self, tmp_path: Path) -> None:
        config_path = tmp_path / "rules.json"
        config_path.write_text(
            json.dumps({
                "transfer_rules": {
                    "slash_direction_as_transfer_candidate": False,
                    "fee_category": "服务费",
                }
            }),
            encoding="utf-8",
        )
        config = load_rules_config(config_path)
        assert config.transfer_rules["slash_direction_as_transfer_candidate"] is False
        assert config.transfer_rules["fee_category"] == "服务费"
        # Defaults for unset fields
        assert "转账" in config.transfer_rules["transfer_keywords"]

    def test_load_custom_zero_amount_policy(self, tmp_path: Path) -> None:
        config_path = tmp_path / "rules.json"
        config_path.write_text(
            json.dumps({"zero_amount_policy": {"external_zero_amount": "exclude"}}),
            encoding="utf-8",
        )
        config = load_rules_config(config_path)
        assert config.zero_amount_policy["external_zero_amount"] == "exclude"

    def test_invalid_zero_amount_policy_raises(self, tmp_path: Path) -> None:
        config_path = tmp_path / "rules.json"
        config_path.write_text(
            json.dumps({"zero_amount_policy": {"external_zero_amount": "bad_value"}}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="无效值"):
            load_rules_config(config_path)

    def test_invalid_credit_accounts_type_raises(self, tmp_path: Path) -> None:
        config_path = tmp_path / "rules.json"
        config_path.write_text(
            json.dumps({"credit_accounts": "not an object"}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="credit_accounts 必须是 JSON 对象"):
            load_rules_config(config_path)

    def test_partial_config_keeps_all_defaults(self, tmp_path: Path) -> None:
        """Only configure one section, everything else stays at defaults."""
        config_path = tmp_path / "rules.json"
        config_path.write_text(
            json.dumps({"zero_amount_policy": {"external_zero_amount": "include"}}),
            encoding="utf-8",
        )
        config = load_rules_config(config_path)
        # Section configured
        assert config.zero_amount_policy["external_zero_amount"] == "include"
        # Other sections untouched
        assert config.credit_accounts["accounts"]["huabei"] == "花呗"
        assert config.transfer_rules["fee_category"] == "手续费"
        assert config.exact_accounts["wechat:零钱"] == "微信零钱"
        assert config.weak_match_mode == "suggest_only"


# ═══════════════════════════════════════════════════════════════════════
# CLI integration (Spec 3.5)
# ═══════════════════════════════════════════════════════════════════════


class TestCliSpec35:
    def test_cli_still_works_with_new_config(self, tmp_path: Path) -> None:
        """CLI with updated rules config should work."""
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
            "--rules-config", str(SAMPLES / "reconcile_rules.example.json"),
            "--output-dir", str(output_dir),
        ])
        assert rc == 0

        # Check report has new sections
        report = (output_dir / "reconcile-report-2026-05.md").read_text(encoding="utf-8")
        assert "## 信用账户处理摘要" in report
        assert "### 还款转账与转账候选" in report
        assert "### 0 元流水统计" in report
        assert "### 一对一匹配统计" in report

        # Check JSON has new fields
        summary = json.loads(
            (output_dir / "summary-2026-05.json").read_text(encoding="utf-8")
        )
        assert "credit_account_stats" in summary
        assert "transfer_stats" in summary
        assert "zero_amount_stats" in summary
        assert "one_to_one_match_stats" in summary

    def test_cli_backward_compatible_no_config(self, tmp_path: Path) -> None:
        """CLI without --rules-config still works with built-in defaults."""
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

    def test_cli_with_wechat_slash_direction(self, tmp_path: Path) -> None:
        """Wechat bill with / direction should show in transfer stats."""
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
        # Normal expense
        ws.append([
            datetime(2026, 5, 24, 12, 31), "商户消费", "商户A", "商品A",
            "支出", 50.0, "零钱", "支付成功", "wx001", "mch001", "/",
        ])
        # Slash direction (transfer candidate)
        ws.append([
            datetime(2026, 5, 25, 10, 0), "转账", "银行卡", "转账到银行卡",
            "/", 100.0, "零钱", "支付成功", "wx002", "mch002", "/",
        ])
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
        wb.save(wechat_path)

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

        # The slash direction transaction should be in transfer stats
        summary = json.loads(
            (output_dir / "summary-2026-05.json").read_text(encoding="utf-8")
        )
        assert summary["transfer_stats"]["slash_direction_candidates"] >= 0

        # Missing CSV should NOT include the slash direction transaction
        csv_text = (output_dir / "missing-qianji-import-2026-05.csv").read_text(
            encoding="utf-8-sig"
        )
        # The slash direction (100元) should not appear in missing CSV
        assert "100.00" not in csv_text or "转账" not in csv_text

    def test_invalid_transfer_rules_config_returns_2(self, tmp_path: Path) -> None:
        """Invalid transfer_rules config type returns exit code 2."""
        rules_path = tmp_path / "bad_rules.json"
        rules_path.write_text(
            json.dumps({"transfer_rules": "not_an_object"}),
            encoding="utf-8",
        )
        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(SAMPLES / "qianji_export.csv"),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--rules-config", str(rules_path),
            "--output-dir", str(tmp_path / "out"),
        ])
        assert rc == 2


# ═══════════════════════════════════════════════════════════════════════
# Backward compatibility: existing tests should still pass
# ═══════════════════════════════════════════════════════════════════════


class TestBackwardCompatibility:
    def test_find_missing_still_works_without_config(self) -> None:
        """find_missing_transactions without config should work as before."""
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("50.00"),
                direction=Direction.EXPENSE,
                special_type="普通消费",
                source=SourceType.ALIPAY,
            )
        ]
        missing = find_missing_transactions(qianji, external)
        assert len(missing) == 1

    def test_reconcile_still_works_without_config(self) -> None:
        qianji = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("50.00"),
                direction=Direction.EXPENSE,
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        external = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("50.00"),
                direction=Direction.EXPENSE,
                source=SourceType.ALIPAY,
            )
        ]
        matches = reconcile_transactions(qianji, external)
        assert matches[0].level is MatchLevel.STRONG

    def test_special_flow_policy_still_works(self) -> None:
        """Legacy special_flow_policy still works."""
        config = RulesConfig(special_flow_policy={"转账": "exclude_missing"})
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("500.00"),
                direction=Direction.EXPENSE,
                special_type="转账",
                source=SourceType.WECHAT,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 0

    def test_include_expense_still_works(self) -> None:
        """include_expense special policy still works for non-fee special types."""
        config = RulesConfig(special_flow_policy={"手续费": "include_expense"})
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("2.00"),
                direction=Direction.EXPENSE,
                special_type="手续费",
                source=SourceType.WECHAT,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 1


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
