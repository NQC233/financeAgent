from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any


class SourceType(str, Enum):
    QIANJI_EXPORT = "qianji_export"
    QIANJI_IMPORT_TEMPLATE = "qianji_import_template"
    WECHAT = "wechat"
    ALIPAY = "alipay"


class Direction(str, Enum):
    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"
    NEUTRAL = "neutral"

    @property
    def qianji_label(self) -> str:
        labels = {
            Direction.INCOME: "收入",
            Direction.EXPENSE: "支出",
            Direction.TRANSFER: "转账",
            Direction.NEUTRAL: "不计收支",
        }
        return labels[self]


class MatchLevel(str, Enum):
    STRONG = "strong"
    MEDIUM = "medium"
    WEAK = "weak"
    UNMATCHED = "unmatched"


@dataclass(frozen=True)
class TransactionRecord:
    source: SourceType
    transaction_time: datetime
    amount: Decimal
    direction: Direction
    account_name: str
    counterparty: str
    category: str
    subcategory: str
    description: str
    raw_data: dict[str, Any]
    special_type: str = "普通消费"


@dataclass(frozen=True)
class MatchResult:
    external: TransactionRecord
    qianji: TransactionRecord | None
    level: MatchLevel
    reason: str
    weak_match_candidates: list = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.weak_match_candidates is None:
            object.__setattr__(self, "weak_match_candidates", [])


@dataclass(frozen=True)
class MissingTransaction:
    transaction: TransactionRecord
    suggested_qianji_category: str
    suggested_qianji_subcategory: str
    suggested_account: str
    suggested_note: str


@dataclass(frozen=True)
class QianjiImportTemplate:
    headers: list[str]


@dataclass(frozen=True)
class AccountMappingResult:
    account: str
    """Suggested account name for Qianji import."""
    match_type: str
    """How the account was resolved: 'exact', 'contains', 'source_default', 'fallback_default'."""


@dataclass(frozen=True)
class CategorySuggestion:
    category: str
    """Suggested primary category."""
    subcategory: str
    """Suggested secondary category."""
    matched_keyword: str
    """The keyword that triggered the match, or empty string."""


@dataclass(frozen=True)
class WeakMatchCandidate:
    external: TransactionRecord
    qianji: TransactionRecord
    reason: str
    """Human-readable explanation of why this is a weak match candidate."""


@dataclass(frozen=True)
class BalanceAccount:
    """A single balance entry parsed from user-provided balance text."""

    name: str
    """Display name of the account (e.g. 微信余额, 花呗欠款)."""
    amount: Decimal
    """Non-negative balance amount."""
    kind: str
    """One of ``"asset"``, ``"liability"``, or ``"total"``."""


@dataclass(frozen=True)
class BalanceSnapshot:
    """Parsed balance input snapshot."""

    total_assets: Decimal
    """User-reported total assets."""
    asset_accounts: list[BalanceAccount]
    """Individual asset accounts (excludes total_assets entry)."""
    liability_accounts: list[BalanceAccount]
    """Individual liability accounts."""


@dataclass(frozen=True)
class BalanceCheckResult:
    """Result of comparing user-reported balance against ledger estimate."""

    provided: bool
    """Whether balance input was provided."""
    total_assets: Decimal | None
    """User-reported total assets (None if not provided)."""
    ledger_assets_estimate: Decimal | None
    """Estimated assets from Qianji ledger (None if not provided)."""
    difference: Decimal | None
    """``total_assets - ledger_assets_estimate`` (None if not provided)."""
    status: str
    """One of ``"ok"``, ``"warning"``, ``"mismatch"``, ``"not_provided"``."""


@dataclass(frozen=True)
class LiabilitySummary:
    """Summary of user-reported liabilities."""

    provided: bool
    total_liabilities: Decimal
    count: int


@dataclass(frozen=True)
class CashflowSummary:
    """Monthly cashflow summary."""

    income_total: Decimal
    expense_total: Decimal
    missing_expense_total: Decimal
    net_cashflow: Decimal


@dataclass(frozen=True)
class MonthlyAlert:
    """A single alert for the monthly report."""

    level: str
    """``"warning"`` or ``"info"``."""
    code: str
    """Machine-readable alert code."""
    message: str
    """Human-readable alert message."""


@dataclass(frozen=True)
class TransactionTreatment:
    """Result of classifying a transaction's treatment in reconciliation.

    The ``treatment_type`` determines whether and how a transaction enters
    the missing-import CSV, report statistics, or is excluded entirely.
    """

    treatment_type: str
    """One of: normal_expense, delayed_credit, credit_repayment,
    transfer_candidate, fee_expense, zero_amount, manual_source."""

    suggested_account: str = ""
    """Suggested Qianji account when treatment overrides the default mapping."""

    suggested_category: str = ""
    """Suggested Qianji primary category override."""

    suggested_subcategory: str = ""
    """Suggested Qianji secondary category override."""

    reason: str = ""
    """Human-readable explanation of the classification."""


@dataclass(frozen=True)
class CreditAccountStats:
    """Statistics about credit account processing."""

    huabei_expense_confirmed: int = 0
    delayed_report_only: int = 0
    manual_source_skipped: int = 0
    repayment_transfer: int = 0


@dataclass(frozen=True)
class TransferStats:
    """Statistics about transfer and fee processing."""

    slash_direction_candidates: int = 0
    repayment_transfers: int = 0
    fee_expenses: int = 0


@dataclass(frozen=True)
class ZeroAmountStats:
    """Statistics about zero-amount external transactions."""

    external_zero_amount: int = 0
    report_only: int = 0
    included: int = 0


@dataclass(frozen=True)
class OneToOneMatchStats:
    """Statistics about one-to-one matching constraint."""

    matched_external: int = 0
    unique_qianji_matched: int = 0
    duplicate_prevented: int = 0


@dataclass(frozen=True)
class RulesConfig:
    """Immutable rules configuration for reconciliation."""

    # Account mapping
    default_account: str = "待确认账户"
    source_defaults: dict[str, str] = None  # type: ignore[assignment]
    exact_accounts: dict[str, str] = None  # type: ignore[assignment]
    contains_accounts: list[dict[str, str]] = None  # type: ignore[assignment]

    # Category rules
    category_rules: list[dict] = None  # type: ignore[assignment]

    # Special flow policy
    special_flow_policy: dict[str, str] = None  # type: ignore[assignment]

    # Weak match
    weak_match_mode: str = "suggest_only"
    weak_match_max_days: int = 3
    weak_match_min_keyword_length: int = 2

    # ── Spec 3.5: credit accounts ─────────────────────────────────────
    credit_accounts: dict = None  # type: ignore[assignment]

    # ── Spec 3.5: transfer rules ──────────────────────────────────────
    transfer_rules: dict = None  # type: ignore[assignment]

    # ── Spec 3.5: zero amount policy ──────────────────────────────────
    zero_amount_policy: dict = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.source_defaults is None:
            object.__setattr__(self, "source_defaults", {"wechat": "微信零钱", "alipay": "支付宝余额"})
        if self.exact_accounts is None:
            object.__setattr__(
                self,
                "exact_accounts",
                {
                    "wechat:零钱": "微信零钱",
                    "wechat:零钱通": "微信零钱通",
                    "alipay:余额": "支付宝余额",
                    "alipay:余额宝": "余额宝",
                    "alipay:花呗": "花呗",
                },
            )
        if self.contains_accounts is None:
            object.__setattr__(
                self,
                "contains_accounts",
                [
                    {"source": "alipay", "keyword": "招商银行", "account": "招商银行卡"},
                    {"source": "wechat", "keyword": "银行卡", "account": "银行卡"},
                ],
            )
        if self.category_rules is None:
            object.__setattr__(
                self,
                "category_rules",
                [
                    {"keywords": ["早餐", "餐饮", "饭店", "咖啡", "外卖"], "category": "餐饮", "subcategory": ""},
                    {"keywords": ["地铁", "公交", "打车", "停车"], "category": "交通", "subcategory": ""},
                    {"keywords": ["超市", "便利店", "淘宝", "拼多多", "京东"], "category": "购物", "subcategory": ""},
                ],
            )
        if self.special_flow_policy is None:
            object.__setattr__(
                self,
                "special_flow_policy",
                {
                    "退款": "report_only",
                    "转账": "exclude_missing",
                    "红包": "report_only",
                    "提现": "exclude_missing",
                    "手续费": "include_expense",
                    "群收款": "report_only",
                },
            )
        if self.credit_accounts is None:
            object.__setattr__(
                self,
                "credit_accounts",
                {
                    "accounts": {
                        "huabei": "花呗",
                        "jd_baitiao": "京东白条",
                        "meituan_monthly": "美团月付",
                    },
                    "manual_sources": ["jd_baitiao", "meituan_monthly"],
                    "delayed_keywords": [
                        "等待确认收货",
                        "待入账",
                        "先用后付",
                        "确认收货后付款",
                    ],
                    "repayment_keywords": [
                        "还款",
                        "自动还款",
                        "主动还款",
                        "信用购还款",
                    ],
                },
            )
        if self.transfer_rules is None:
            object.__setattr__(
                self,
                "transfer_rules",
                {
                    "slash_direction_as_transfer_candidate": True,
                    "transfer_keywords": [
                        "转账",
                        "提现",
                        "转入银行卡",
                        "转出到银行卡",
                    ],
                    "fee_keywords": ["手续费", "服务费"],
                    "fee_category": "手续费",
                    "fee_subcategory": "",
                },
            )
        if self.zero_amount_policy is None:
            object.__setattr__(
                self,
                "zero_amount_policy",
                {"external_zero_amount": "report_only"},
            )
