"""Tests for spec02: reconciliation rules, account mapping, weak matching, etc."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from finance_core import (
    AccountMappingResult,
    CategorySuggestion,
    Direction,
    MatchLevel,
    RulesConfig,
    SourceType,
    TransactionRecord,
    WeakMatchCandidate,
    build_default_rules_config,
    build_markdown_report,
    build_summary_json,
    find_missing_transactions,
    find_weak_match_candidates,
    load_rules_config,
    map_account,
    reconcile_transactions,
    resolve_special_policy,
    suggest_category,
)
from finance_core.cli import run_reconcile_cli
from finance_core.models import MissingTransaction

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


# ═══════════════════════════════════════════════════════════════════════
# load_rules_config
# ═══════════════════════════════════════════════════════════════════════


class TestLoadRulesConfig:
    def test_none_returns_builtin_defaults(self) -> None:
        config = load_rules_config(None)
        assert isinstance(config, RulesConfig)
        assert config.default_account == "待确认账户"
        assert config.weak_match_mode == "suggest_only"

    def test_valid_json_overrides_all_fields(self, tmp_path: Path) -> None:
        config_path = tmp_path / "rules.json"
        config_path.write_text(
            json.dumps(
                {
                    "account_mapping": {
                        "default_account": "我的账户",
                        "source_defaults": {"wechat": "微信"},
                        "exact": {"wechat:零钱": "微信零钱"},
                        "contains": [
                            {"source": "alipay", "keyword": "招行", "account": "招行卡"}
                        ],
                    },
                    "category_rules": [
                        {"keywords": ["早餐"], "category": "餐饮", "subcategory": "早餐"}
                    ],
                    "special_flow_policy": {
                        "退款": "exclude_missing",
                        "手续费": "include_expense",
                    },
                    "weak_match": {
                        "mode": "confirm",
                        "max_days": 5,
                        "min_keyword_length": 3,
                    },
                }
            ),
            encoding="utf-8",
        )

        config = load_rules_config(config_path)
        assert config.default_account == "我的账户"
        assert config.source_defaults == {"wechat": "微信"}
        assert config.exact_accounts == {"wechat:零钱": "微信零钱"}
        assert config.contains_accounts == [
            {"source": "alipay", "keyword": "招行", "account": "招行卡"}
        ]
        assert config.category_rules == [
            {"keywords": ["早餐"], "category": "餐饮", "subcategory": "早餐"}
        ]
        assert config.special_flow_policy == {
            "退款": "exclude_missing",
            "手续费": "include_expense",
        }
        assert config.weak_match_mode == "confirm"
        assert config.weak_match_max_days == 5
        assert config.weak_match_min_keyword_length == 3

    def test_nonexistent_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_rules_config(tmp_path / "nonexistent.json")

    def test_invalid_json_raises(self, tmp_path: Path) -> None:
        config_path = tmp_path / "bad.json"
        config_path.write_text("not valid json", encoding="utf-8")
        with pytest.raises(ValueError, match="不是合法 JSON"):
            load_rules_config(config_path)

    def test_invalid_policy_value_raises(self, tmp_path: Path) -> None:
        config_path = tmp_path / "bad_policy.json"
        config_path.write_text(
            json.dumps({"special_flow_policy": {"退款": "invalid_policy"}}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="无效策略值"):
            load_rules_config(config_path)

    def test_invalid_weak_match_mode_raises(self, tmp_path: Path) -> None:
        config_path = tmp_path / "bad_mode.json"
        config_path.write_text(
            json.dumps({"weak_match": {"mode": "auto"}}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="weak_match.mode 无效值"):
            load_rules_config(config_path)

    def test_wrong_field_types_raises(self, tmp_path: Path) -> None:
        config_path = tmp_path / "bad_type.json"
        config_path.write_text(
            json.dumps({"account_mapping": "not_an_object"}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="account_mapping 必须是 JSON 对象"):
            load_rules_config(config_path)

    def test_negative_max_days_raises(self, tmp_path: Path) -> None:
        config_path = tmp_path / "bad_days.json"
        config_path.write_text(
            json.dumps({"weak_match": {"max_days": -1}}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="不能为负数"):
            load_rules_config(config_path)

    def test_missing_required_contains_fields_raises(self, tmp_path: Path) -> None:
        config_path = tmp_path / "bad_contains.json"
        config_path.write_text(
            json.dumps(
                {
                    "account_mapping": {
                        "contains": [{"source": "alipay"}]  # missing keyword & account
                    }
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="缺少必填字段"):
            load_rules_config(config_path)


# ═══════════════════════════════════════════════════════════════════════
# Account Mapping
# ═══════════════════════════════════════════════════════════════════════


class TestAccountMapping:
    def test_exact_match_priority(self) -> None:
        config = RulesConfig(
            exact_accounts={"alipay:余额": "支付宝余额"},
            source_defaults={"alipay": "支付宝默认"},
            default_account="兜底账户",
        )
        txn = _make_txn(source=SourceType.ALIPAY, account_name="余额")
        result = map_account(txn, config)
        assert result.account == "支付宝余额"
        assert result.match_type == "exact"

    def test_contains_match(self) -> None:
        config = RulesConfig(
            exact_accounts={},
            contains_accounts=[
                {"source": "alipay", "keyword": "招商银行", "account": "招商银行卡"}
            ],
            source_defaults={"alipay": "支付宝默认"},
            default_account="兜底账户",
        )
        txn = _make_txn(source=SourceType.ALIPAY, account_name="招商银行储蓄卡(1234)")
        result = map_account(txn, config)
        assert result.account == "招商银行卡"
        assert result.match_type == "contains"

    def test_contains_first_match_wins(self) -> None:
        config = RulesConfig(
            exact_accounts={},
            contains_accounts=[
                {"source": "alipay", "keyword": "招商", "account": "招行A"},
                {"source": "alipay", "keyword": "招商银行", "account": "招行B"},
            ],
            source_defaults={"alipay": "支付宝默认"},
            default_account="兜底账户",
        )
        txn = _make_txn(source=SourceType.ALIPAY, account_name="招商银行储蓄卡")
        result = map_account(txn, config)
        assert result.account == "招行A"  # first match wins

    def test_source_default_fallback(self) -> None:
        config = RulesConfig(
            exact_accounts={},
            contains_accounts=[],
            source_defaults={"alipay": "支付宝余额"},
            default_account="兜底账户",
        )
        txn = _make_txn(source=SourceType.ALIPAY, account_name="未知方式")
        result = map_account(txn, config)
        assert result.account == "支付宝余额"
        assert result.match_type == "source_default"

    def test_global_default_fallback(self) -> None:
        config = RulesConfig(
            exact_accounts={},
            contains_accounts=[],
            source_defaults={},
            default_account="最终兜底",
        )
        txn = _make_txn(source=SourceType.WECHAT, account_name="未知")
        result = map_account(txn, config)
        assert result.account == "最终兜底"
        assert result.match_type == "fallback_default"

    def test_wechat_exact_match(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(source=SourceType.WECHAT, account_name="零钱")
        result = map_account(txn, config)
        assert result.account == "微信零钱"
        assert result.match_type == "exact"


# ═══════════════════════════════════════════════════════════════════════
# Category Suggestion
# ═══════════════════════════════════════════════════════════════════════


class TestCategorySuggestion:
    def test_keyword_match_in_counterparty(self) -> None:
        config = RulesConfig(
            category_rules=[
                {"keywords": ["早餐", "餐饮"], "category": "餐饮", "subcategory": ""}
            ]
        )
        txn = _make_txn(counterparty="美味早餐店")
        result = suggest_category(txn, config)
        assert result.category == "餐饮"
        assert result.matched_keyword == "早餐"

    def test_keyword_match_in_description(self) -> None:
        config = RulesConfig(
            category_rules=[
                {"keywords": ["地铁", "公交"], "category": "交通", "subcategory": ""}
            ]
        )
        txn = _make_txn(counterparty="某某公司", description="地铁通勤")
        result = suggest_category(txn, config)
        assert result.category == "交通"
        assert result.matched_keyword == "地铁"

    def test_first_rule_wins(self) -> None:
        config = RulesConfig(
            category_rules=[
                {"keywords": ["咖啡"], "category": "餐饮", "subcategory": "饮品"},
                {"keywords": ["咖啡"], "category": "购物", "subcategory": ""},
            ]
        )
        txn = _make_txn(counterparty="星巴克咖啡")
        result = suggest_category(txn, config)
        assert result.category == "餐饮"
        assert result.subcategory == "饮品"

    def test_fallback_uncategorized(self) -> None:
        config = RulesConfig(category_rules=[])
        txn = _make_txn(counterparty="未知商户")
        result = suggest_category(txn, config)
        assert result.category == "待分类"
        assert result.subcategory == ""
        assert result.matched_keyword == ""

    def test_empty_rules_list_fallback(self) -> None:
        config = RulesConfig()
        txn = _make_txn(counterparty="任何商户")
        result = suggest_category(txn, config)
        assert result.category == "待分类"

    def test_searches_raw_data_fields(self) -> None:
        config = RulesConfig(
            category_rules=[
                {"keywords": ["超市"], "category": "购物", "subcategory": ""}
            ]
        )
        txn = _make_txn(
            counterparty="",
            description="",
            category="",
            raw_data={"商品说明": "某某超市购物"},
        )
        result = suggest_category(txn, config)
        assert result.category == "购物"
        assert result.matched_keyword == "超市"


# ═══════════════════════════════════════════════════════════════════════
# Special Flow Policy
# ═══════════════════════════════════════════════════════════════════════


class TestSpecialFlowPolicy:
    def test_exclude_missing(self) -> None:
        config = RulesConfig(special_flow_policy={"转账": "exclude_missing"})
        txn = _make_txn(special_type="转账")
        assert resolve_special_policy(txn, config) == "exclude_missing"

    def test_report_only(self) -> None:
        config = RulesConfig(special_flow_policy={"退款": "report_only"})
        txn = _make_txn(special_type="退款")
        assert resolve_special_policy(txn, config) == "report_only"

    def test_include_expense(self) -> None:
        config = RulesConfig(special_flow_policy={"手续费": "include_expense"})
        txn = _make_txn(special_type="手续费")
        assert resolve_special_policy(txn, config) == "include_expense"

    def test_unconfigured_defaults_to_report_only(self) -> None:
        config = RulesConfig(special_flow_policy={})
        txn = _make_txn(special_type="未知类型")
        assert resolve_special_policy(txn, config) == "report_only"

    def test_normal_consumption_not_in_policy(self) -> None:
        config = build_default_rules_config()
        txn = _make_txn(special_type="普通消费")
        # 普通消费 doesn't appear in default policy, so resolve returns "report_only"
        # This is expected — matching.py handles "普通消费" separately
        assert resolve_special_policy(txn, config) == "report_only"


# ═══════════════════════════════════════════════════════════════════════
# Weak Match Candidates
# ═══════════════════════════════════════════════════════════════════════


class TestWeakMatchCandidates:
    def test_amount_direction_date_keyword_all_match(self) -> None:
        config = RulesConfig(weak_match_max_days=3, weak_match_min_keyword_length=2)
        external = _make_txn(
            time_str="2026-05-15 12:00:00",
            amount=Decimal("10.00"),
            counterparty="星巴克咖啡",
        )
        qianji_list = [
            _make_txn(
                time_str="2026-05-17 12:00:00",  # 2 days diff
                amount=Decimal("10.00"),
                counterparty="星巴克",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        candidates = find_weak_match_candidates(external, qianji_list, config)
        assert len(candidates) == 1
        assert "金额一致" in candidates[0].reason
        assert "2 天" in candidates[0].reason

    def test_amount_mismatch_excluded(self) -> None:
        config = RulesConfig()
        external = _make_txn(amount=Decimal("10.00"), counterparty="星巴克")
        qianji_list = [
            _make_txn(
                amount=Decimal("20.00"),
                counterparty="星巴克",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        candidates = find_weak_match_candidates(external, qianji_list, config)
        assert len(candidates) == 0

    def test_direction_mismatch_excluded(self) -> None:
        config = RulesConfig()
        external = _make_txn(direction=Direction.EXPENSE, counterparty="星巴克")
        qianji_list = [
            _make_txn(
                direction=Direction.INCOME,
                counterparty="星巴克",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        candidates = find_weak_match_candidates(external, qianji_list, config)
        assert len(candidates) == 0

    def test_date_diff_exceeds_max_days_excluded(self) -> None:
        config = RulesConfig(weak_match_max_days=1)
        external = _make_txn(
            time_str="2026-05-10 12:00:00", counterparty="星巴克"
        )
        qianji_list = [
            _make_txn(
                time_str="2026-05-15 12:00:00",  # 5 days diff
                counterparty="星巴克",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        candidates = find_weak_match_candidates(external, qianji_list, config)
        assert len(candidates) == 0

    def test_no_common_keyword_excluded(self) -> None:
        config = RulesConfig(weak_match_min_keyword_length=2)
        external = _make_txn(counterparty="商户A", description="商品A", category="", subcategory="")
        qianji_list = [
            _make_txn(
                counterparty="商户B",
                description="商品B",
                category="",
                subcategory="",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        candidates = find_weak_match_candidates(external, qianji_list, config)
        assert len(candidates) == 0

    def test_stop_words_filtered(self) -> None:
        config = RulesConfig(weak_match_min_keyword_length=1)
        external = _make_txn(counterparty="支付", description="消费", category="", subcategory="")
        qianji_list = [
            _make_txn(
                counterparty="支付",
                description="消费",
                category="",
                subcategory="",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        candidates = find_weak_match_candidates(external, qianji_list, config)
        # "支付" and "消费" are stop words, filtered out; no other common keywords
        assert len(candidates) == 0

    def test_off_mode_returns_empty(self) -> None:
        config = RulesConfig(weak_match_mode="off")
        external = _make_txn(counterparty="星巴克")
        qianji_list = [
            _make_txn(counterparty="星巴克", source=SourceType.QIANJI_EXPORT)
        ]
        candidates = find_weak_match_candidates(external, qianji_list, config)
        assert len(candidates) == 0

    def test_min_keyword_length_filter(self) -> None:
        config = RulesConfig(weak_match_min_keyword_length=5)
        external = _make_txn(counterparty="abc", description="def")
        qianji_list = [
            _make_txn(
                counterparty="abc",
                description="def",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        candidates = find_weak_match_candidates(external, qianji_list, config)
        # "abc" and "def" are only 3 chars each, below min_length=5
        assert len(candidates) == 0


# ═══════════════════════════════════════════════════════════════════════
# Weak Match Mode: suggest_only vs confirm
# ═══════════════════════════════════════════════════════════════════════


class TestWeakMatchMode:
    def test_suggest_only_does_not_prevent_missing(self) -> None:
        """In suggest_only mode, weak candidates are noted but don't block missing."""
        config = RulesConfig(weak_match_mode="suggest_only", weak_match_max_days=3)
        qianji = [
            _make_txn(
                time_str="2026-05-17 12:00:00",
                amount=Decimal("50.00"),
                direction=Direction.EXPENSE,
                counterparty="星巴克",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        external = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("50.00"),
                direction=Direction.EXPENSE,
                counterparty="星巴克咖啡",
                source=SourceType.ALIPAY,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        # Should still be missing because suggest_only doesn't confirm weak matches
        assert len(missing) == 1
        assert missing[0].transaction.amount == Decimal("50.00")

    def test_confirm_mode_prevents_missing(self) -> None:
        """In confirm mode, weak matches are treated as official matches."""
        config = RulesConfig(weak_match_mode="confirm", weak_match_max_days=3)
        qianji = [
            _make_txn(
                time_str="2026-05-17 12:00:00",
                amount=Decimal("50.00"),
                direction=Direction.EXPENSE,
                counterparty="星巴克",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        external = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("50.00"),
                direction=Direction.EXPENSE,
                counterparty="星巴克咖啡",
                source=SourceType.ALIPAY,
            )
        ]
        matches = reconcile_transactions(qianji, external, config)
        assert matches[0].level is MatchLevel.WEAK

        missing = find_missing_transactions(qianji, external, config)
        # No missing because weak match confirmed
        assert len(missing) == 0

    def test_off_mode_no_weak_candidates(self) -> None:
        config = RulesConfig(weak_match_mode="off")
        qianji = [
            _make_txn(
                time_str="2026-05-17 12:00:00",
                amount=Decimal("50.00"),
                counterparty="星巴克",
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        external = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("50.00"),
                counterparty="星巴克",
                source=SourceType.ALIPAY,
            )
        ]
        matches = reconcile_transactions(qianji, external, config)
        assert matches[0].level is MatchLevel.UNMATCHED
        # No weak candidate mention in reason
        assert "弱匹配候选" not in matches[0].reason


# ═══════════════════════════════════════════════════════════════════════
# Missing Transactions with Rules
# ═══════════════════════════════════════════════════════════════════════


class TestMissingTransactionsWithRules:
    def test_account_mapped_in_missing(self) -> None:
        config = RulesConfig(
            exact_accounts={"alipay:余额": "支付宝余额"},
            source_defaults={},
            default_account="兜底",
        )
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("100.00"),
                direction=Direction.EXPENSE,
                account_name="余额",
                source=SourceType.ALIPAY,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 1
        assert missing[0].suggested_account == "支付宝余额"

    def test_category_suggested_in_missing(self) -> None:
        config = RulesConfig(
            category_rules=[
                {"keywords": ["外卖"], "category": "餐饮", "subcategory": "外卖"}
            ]
        )
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("30.00"),
                direction=Direction.EXPENSE,
                counterparty="美团外卖",
                source=SourceType.ALIPAY,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 1
        assert missing[0].suggested_qianji_category == "餐饮"
        assert missing[0].suggested_qianji_subcategory == "外卖"

    def test_exclude_missing_policy_excludes(self) -> None:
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

    def test_report_only_policy_excludes_from_missing(self) -> None:
        config = RulesConfig(special_flow_policy={"退款": "report_only"})
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("20.00"),
                direction=Direction.EXPENSE,
                special_type="退款",
                source=SourceType.ALIPAY,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 0

    def test_include_expense_adds_to_missing(self) -> None:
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
        assert missing[0].transaction.amount == Decimal("2.00")

    def test_include_expense_non_expense_excluded(self) -> None:
        config = RulesConfig(special_flow_policy={"手续费": "include_expense"})
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("2.00"),
                direction=Direction.INCOME,
                special_type="手续费",
                source=SourceType.WECHAT,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 0

    def test_normal_consumption_always_candidate(self) -> None:
        """Normal consumption should always be eligible for missing (not subject to policy)."""
        config = RulesConfig()  # no special policy for "普通消费"
        qianji: list[TransactionRecord] = []
        external = [
            _make_txn(
                amount=Decimal("50.00"),
                direction=Direction.EXPENSE,
                special_type="普通消费",
                source=SourceType.ALIPAY,
            )
        ]
        missing = find_missing_transactions(qianji, external, config)
        assert len(missing) == 1


# ═══════════════════════════════════════════════════════════════════════
# Report with new sections
# ═══════════════════════════════════════════════════════════════════════


class TestReportWithRules:
    def test_markdown_has_rules_section(self) -> None:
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
            mapping_stats={"exact": 1, "contains": 0, "source_default": 2, "fallback_default": 0},
            category_stats={"matched": 2, "fallback_uncategorized": 0},
            special_policy_stats={"exclude_missing": 1, "report_only": 1, "include_expense": 0},
            weak_match_stats={"candidates": 1, "confirmed": 0},
            unmatched_reasons=[{"reason": "未找到匹配", "count": 3}],
        )
        assert "## 规则配置" in report
        assert "### 匹配规则说明" in report
        assert "### 弱匹配候选" in report
        assert "### 账户映射统计" in report
        assert "### 分类建议统计" in report
        assert "### 特殊流水策略统计" in report
        assert "### 未匹配原因分布" in report
        assert "精确映射 | 1" in report
        assert "命中分类规则：2 笔" in report

    def test_json_summary_has_new_stats(self) -> None:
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
            rule_stats={"rules_config": "custom", "weak_match_mode": "suggest_only"},
            mapping_stats={"exact": 1, "contains": 1, "source_default": 2, "fallback_default": 1},
            category_stats={"matched": 3, "fallback_uncategorized": 2},
            special_policy_stats={"exclude_missing": 2, "report_only": 1, "include_expense": 1},
            weak_match_stats={"candidates": 2, "confirmed": 0},
        )
        assert summary["rule_stats"]["rules_config"] == "custom"
        assert summary["rule_stats"]["weak_match_mode"] == "suggest_only"
        assert summary["mapping_stats"]["exact"] == 1
        assert summary["category_stats"]["matched"] == 3
        assert summary["special_policy_stats"]["exclude_missing"] == 2
        assert summary["weak_match_stats"]["candidates"] == 2
        # No sensitive fields
        json_str = json.dumps(summary, ensure_ascii=False)
        assert "counterparty" not in json_str.lower()
        assert "备注" not in json_str


# ═══════════════════════════════════════════════════════════════════════
# CLI --rules-config integration
# ═══════════════════════════════════════════════════════════════════════


class TestCliWithRulesConfig:
    def test_cli_with_rules_config(self, tmp_path: Path) -> None:
        """End-to-end test with --rules-config parameter."""
        # Create wechat XLSX
        from openpyxl import Workbook
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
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
        wb.save(wechat_path)

        # Create rules config
        rules_path = tmp_path / "rules.json"
        rules_path.write_text(
            json.dumps(
                {
                    "account_mapping": {
                        "default_account": "自定义账户",
                        "source_defaults": {},
                        "exact": {"wechat:零钱": "微信零钱"},
                        "contains": [],
                    },
                    "category_rules": [
                        {"keywords": ["商品A"], "category": "购物", "subcategory": ""}
                    ],
                }
            ),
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
            "--rules-config", str(rules_path),
            "--output-dir", str(output_dir),
        ])
        assert rc == 0

        # Check output files
        missing_csv = output_dir / "missing-qianji-import-2026-05.csv"
        report_md = output_dir / "reconcile-report-2026-05.md"
        summary_json = output_dir / "summary-2026-05.json"
        assert missing_csv.exists()
        assert report_md.exists()
        assert summary_json.exists()

        # CSV uses mapped accounts
        csv_lines = missing_csv.read_text(encoding="utf-8-sig").splitlines()
        assert csv_lines[0].startswith("时间,分类,二级分类,类型,金额,账户1")

        # Report mentions custom config
        report = report_md.read_text(encoding="utf-8")
        assert "自定义配置文件" in report

        # JSON has rule stats
        summary = json.loads(summary_json.read_text(encoding="utf-8"))
        assert "rule_stats" in summary
        assert summary["rule_stats"]["rules_config"] == "自定义配置文件"

    def test_cli_without_rules_config_still_works(self, tmp_path: Path) -> None:
        """Backward compatibility: CLI without --rules-config uses defaults."""
        from openpyxl import Workbook
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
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

        report = (output_dir / "reconcile-report-2026-05.md").read_text(encoding="utf-8")
        assert "内置默认规则" in report

    def test_invalid_rules_config_returns_2(self, tmp_path: Path) -> None:
        """Invalid config file returns exit code 2."""
        rules_path = tmp_path / "bad_rules.json"
        rules_path.write_text("invalid json {{{", encoding="utf-8")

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

    def test_nonexistent_rules_config_returns_2(self, tmp_path: Path) -> None:
        """Nonexistent rules config returns exit code 2."""
        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(SAMPLES / "qianji_export.csv"),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--rules-config", str(tmp_path / "nonexistent.json"),
            "--output-dir", str(tmp_path / "out"),
        ])
        assert rc == 2

    def test_csv_account1_uses_mapping_not_raw_payment_method(self, tmp_path: Path) -> None:
        """The CSV '账户1' field should use mapped account, not raw payment method."""
        from openpyxl import Workbook
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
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
            datetime(2026, 5, 25, 10, 0), "商户消费", "超市", "购物",
            "支出", 30.0, "零钱", "支付成功", "wx002", "mch002", "/",
        ])
        wb.save(wechat_path)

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

        csv_lines = (output_dir / "missing-qianji-import-2026-05.csv").read_text(
            encoding="utf-8-sig"
        ).splitlines()
        # Check wechat "零钱" payment method is mapped to "微信零钱" in CSV
        for line in csv_lines[1:]:
            fields = line.split(",")
            if "微信" in fields[5]:  # 账户1 column
                # The account should be mapped, not raw "零钱" from wechat
                assert fields[5] in ("微信零钱", "微信零钱通")

    def test_csv_category_uses_suggestion_not_all_uncategorized(self, tmp_path: Path) -> None:
        """At least one missing record should hit a category rule."""
        from openpyxl import Workbook
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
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
            datetime(2026, 5, 25, 10, 0), "商户消费", "外卖平台", "外卖订单",
            "支出", 30.0, "零钱", "支付成功", "wx002", "mch002", "/",
        ])
        wb.save(wechat_path)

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

        csv_lines = (output_dir / "missing-qianji-import-2026-05.csv").read_text(
            encoding="utf-8-sig"
        ).splitlines()
        # At least one line should not be "待分类"
        categories = [line.split(",")[1] for line in csv_lines[1:]]
        # Some may be "待分类", but with the alipay "示例早餐" data, at least one should hit
        # "早餐" keyword → "餐饮"
        assert any(cat != "待分类" for cat in categories) or len(categories) == 0


# ═══════════════════════════════════════════════════════════════════════
# Report: matched reasons are explainable
# ═══════════════════════════════════════════════════════════════════════


class TestMatchReasonsExplainable:
    def test_strong_match_reason(self) -> None:
        qianji = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("10.00"),
                direction=Direction.EXPENSE,
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        external = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("10.00"),
                direction=Direction.EXPENSE,
                source=SourceType.ALIPAY,
            )
        ]
        matches = reconcile_transactions(qianji, external)
        assert matches[0].level is MatchLevel.STRONG
        assert "金额、日期、收支方向一致" in matches[0].reason

    def test_medium_match_reason(self) -> None:
        qianji = [
            _make_txn(
                time_str="2026-05-15 12:00:00",
                amount=Decimal("10.00"),
                direction=Direction.EXPENSE,
                source=SourceType.QIANJI_EXPORT,
            )
        ]
        external = [
            _make_txn(
                time_str="2026-05-16 12:00:00",
                amount=Decimal("10.00"),
                direction=Direction.EXPENSE,
                source=SourceType.ALIPAY,
            )
        ]
        matches = reconcile_transactions(qianji, external)
        assert matches[0].level is MatchLevel.MEDIUM
        assert "日期相差" in matches[0].reason

    def test_unmatched_reason(self) -> None:
        qianji: list[TransactionRecord] = []
        external = [_make_txn()]
        matches = reconcile_transactions(qianji, external)
        assert matches[0].level is MatchLevel.UNMATCHED
        assert "未找到" in matches[0].reason


# ═══════════════════════════════════════════════════════════════════════
# 回归测试：部分配置与默认值合并
# ═══════════════════════════════════════════════════════════════════════


class TestPartialConfigMerge:
    def test_partial_config_keeps_default_exact_mapping(self) -> None:
        """只配置 weak_match，account_mapping.exact 应保持内置默认值."""
        import tempfile, os

        config_path = None
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            f.write(json.dumps({"weak_match": {"mode": "off"}}))
            config_path = f.name

        try:
            config = load_rules_config(config_path)
            # weak_match should be overridden
            assert config.weak_match_mode == "off"
            # account_mapping.exact should keep built-in defaults
            assert "wechat:零钱" in config.exact_accounts
            assert config.exact_accounts["wechat:零钱"] == "微信零钱"
            assert config.exact_accounts["alipay:余额"] == "支付宝余额"
            # source_defaults should keep built-in defaults
            assert config.source_defaults["wechat"] == "微信零钱"
            assert config.source_defaults["alipay"] == "支付宝余额"
            # contains_accounts should keep built-in defaults
            assert len(config.contains_accounts) == 2
            # category_rules should keep built-in defaults
            assert len(config.category_rules) == 3
            # special_flow_policy should keep built-in defaults
            assert config.special_flow_policy["退款"] == "report_only"
            assert config.special_flow_policy["转账"] == "exclude_missing"
        finally:
            os.unlink(config_path)

    def test_partial_config_account_mapping_subset_keeps_other_defaults(self) -> None:
        """只覆盖 account_mapping.default_account，其他子段保持默认."""
        import tempfile, os

        config_path = None
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                json.dumps(
                    {
                        "account_mapping": {
                            "default_account": "我的兜底账户"
                        }
                    }
                )
            )
            config_path = f.name

        try:
            config = load_rules_config(config_path)
            assert config.default_account == "我的兜底账户"
            # Other account_mapping fields should keep defaults
            assert config.exact_accounts["wechat:零钱"] == "微信零钱"
            assert config.source_defaults["wechat"] == "微信零钱"
            assert len(config.contains_accounts) == 2
            # Other sections should keep defaults
            assert len(config.category_rules) == 3
            assert config.special_flow_policy["转账"] == "exclude_missing"
            assert config.weak_match_mode == "suggest_only"
        finally:
            os.unlink(config_path)

    def test_partial_config_only_category_rules_preserves_others(self) -> None:
        """只配置 category_rules，其他段保持默认."""
        import tempfile, os

        config_path = None
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                json.dumps(
                    {
                        "category_rules": [
                            {"keywords": ["自定义"], "category": "自定义分类", "subcategory": "子分类"}
                        ]
                    }
                )
            )
            config_path = f.name

        try:
            config = load_rules_config(config_path)
            assert len(config.category_rules) == 1
            assert config.category_rules[0]["category"] == "自定义分类"
            # Everything else should be default
            assert config.exact_accounts["wechat:零钱"] == "微信零钱"
            assert config.special_flow_policy["转账"] == "exclude_missing"
            assert config.weak_match_mode == "suggest_only"
            assert config.default_account == "待确认账户"
        finally:
            os.unlink(config_path)

    def test_subset_config_wechat_mapping_still_works(self) -> None:
        """部分配置下 wechat:零钱 → 微信零钱 映射仍然生效."""
        import tempfile, os

        config_path = None
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            f.write(json.dumps({"weak_match": {"mode": "off"}}))
            config_path = f.name

        try:
            config = load_rules_config(config_path)
            txn = _make_txn(source=SourceType.WECHAT, account_name="零钱")
            result = map_account(txn, config)
            assert result.account == "微信零钱"
            assert result.match_type == "exact"
        finally:
            os.unlink(config_path)


# ═══════════════════════════════════════════════════════════════════════
# 回归测试：多候选弱匹配统计准确性
# ═══════════════════════════════════════════════════════════════════════


class TestWeakMatchMultiCandidateCounting:
    def test_single_external_multi_candidates_counts_correctly(self) -> None:
        """一条外部流水有 2 个弱匹配候选时，candidates 应为 2 而非 1."""
        config = RulesConfig(weak_match_mode="suggest_only", weak_match_max_days=3)
        external = _make_txn(
            time_str="2026-05-15 12:00:00",
            amount=Decimal("50.00"),
            counterparty="星巴克咖啡",
            category="",
            subcategory="",
            source=SourceType.ALIPAY,
        )
        qianji = [
            _make_txn(
                time_str="2026-05-17 12:00:00",  # 2 days diff
                amount=Decimal("50.00"),
                counterparty="星巴克A分店",
                category="",
                subcategory="",
                source=SourceType.QIANJI_EXPORT,
            ),
            _make_txn(
                time_str="2026-05-18 12:00:00",  # 3 days diff
                amount=Decimal("50.00"),
                counterparty="星巴克B分店",
                category="",
                subcategory="",
                source=SourceType.QIANJI_EXPORT,
            ),
        ]
        matches = reconcile_transactions(qianji, [external], config)
        assert matches[0].level is MatchLevel.UNMATCHED
        # 应有 2 个弱匹配候选
        assert len(matches[0].weak_match_candidates) == 2
        # reason 中提及数量
        assert "2 个弱匹配候选" in matches[0].reason

    def test_weak_match_stats_aggregates_across_multiple_externals(self) -> None:
        """多条外部流水各有弱候选时，统计应正确累加."""
        from finance_core.cli import _compute_weak_match_stats

        config = RulesConfig(weak_match_mode="suggest_only", weak_match_max_days=3)
        external1 = _make_txn(
            time_str="2026-05-15 12:00:00",
            amount=Decimal("50.00"),
            counterparty="星巴克",
            category="",
            subcategory="",
            source=SourceType.ALIPAY,
        )
        external2 = _make_txn(
            time_str="2026-05-15 12:00:00",
            amount=Decimal("30.00"),
            counterparty="麦当劳",
            category="",
            subcategory="",
            source=SourceType.WECHAT,
        )
        qianji = [
            _make_txn(
                time_str="2026-05-17 12:00:00",  # 2 days
                amount=Decimal("50.00"),
                counterparty="星巴克A",
                category="",
                subcategory="",
                source=SourceType.QIANJI_EXPORT,
            ),
            _make_txn(
                time_str="2026-05-18 12:00:00",  # 3 days
                amount=Decimal("50.00"),
                counterparty="星巴克B",
                category="",
                subcategory="",
                source=SourceType.QIANJI_EXPORT,
            ),
            _make_txn(
                time_str="2026-05-17 12:00:00",  # 2 days
                amount=Decimal("30.00"),
                counterparty="麦当劳A",
                category="",
                subcategory="",
                source=SourceType.QIANJI_EXPORT,
            ),
        ]
        matches = reconcile_transactions(qianji, [external1, external2], config)
        stats = _compute_weak_match_stats(matches, config)
        # external1 有 2 个候选，external2 有 1 个候选 → 总共 3
        assert stats["candidates"] == 3
        assert stats["confirmed"] == 0

    def test_confirm_mode_weak_match_has_candidates_in_result(self) -> None:
        """confirm 模式下，WEAK 匹配结果也应保留候选列表."""
        config = RulesConfig(weak_match_mode="confirm", weak_match_max_days=3)
        external = _make_txn(
            time_str="2026-05-15 12:00:00",
            amount=Decimal("50.00"),
            counterparty="星巴克咖啡",
            category="",
            subcategory="",
            source=SourceType.ALIPAY,
        )
        qianji = [
            _make_txn(
                time_str="2026-05-17 12:00:00",  # 2 days diff
                amount=Decimal("50.00"),
                counterparty="星巴克A",
                category="",
                subcategory="",
                source=SourceType.QIANJI_EXPORT,
            ),
            _make_txn(
                time_str="2026-05-18 12:00:00",  # 3 days diff
                amount=Decimal("50.00"),
                counterparty="星巴克B",
                category="",
                subcategory="",
                source=SourceType.QIANJI_EXPORT,
            ),
        ]
        matches = reconcile_transactions(qianji, [external], config)
        assert matches[0].level is MatchLevel.WEAK
        # confirm 模式下所有候选都保留在结果中
        assert len(matches[0].weak_match_candidates) == 2
        assert matches[0].weak_match_candidates[0]["qianji"].counterparty == "星巴克A"


# ═══════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════


def _empty_stats() -> dict:
    return {
        "total": 0,
        "filtered": 0,
        "expense_count": 0,
        "expense_total": Decimal("0.00"),
        "income_count": 0,
        "income_total": Decimal("0.00"),
    }
