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
