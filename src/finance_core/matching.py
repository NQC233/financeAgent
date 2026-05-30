from __future__ import annotations

from finance_core.models import Direction, MatchLevel, MatchResult, MissingTransaction, TransactionRecord

EXCLUDED_MISSING_TYPES = {"退款", "转账", "红包", "提现", "群收款"}


def reconcile_transactions(
    qianji_transactions: list[TransactionRecord],
    external_transactions: list[TransactionRecord],
) -> list[MatchResult]:
    return [_match_one(qianji_transactions, external) for external in external_transactions]


def find_missing_transactions(
    qianji_transactions: list[TransactionRecord],
    external_transactions: list[TransactionRecord],
) -> list[MissingTransaction]:
    results = []
    for match in reconcile_transactions(qianji_transactions, external_transactions):
        transaction = match.external
        if match.level is not MatchLevel.UNMATCHED:
            continue
        if transaction.direction is not Direction.EXPENSE:
            continue
        if transaction.special_type in EXCLUDED_MISSING_TYPES:
            continue
        results.append(
            MissingTransaction(
                transaction=transaction,
                suggested_qianji_category="待分类",
                suggested_qianji_subcategory="",
                suggested_account=transaction.account_name,
                suggested_note=_build_note(transaction),
            )
        )
    return results


def _match_one(qianji_transactions: list[TransactionRecord], external: TransactionRecord) -> MatchResult:
    candidates = [
        item
        for item in qianji_transactions
        if item.amount == external.amount and item.direction is external.direction
    ]
    for candidate in candidates:
        if candidate.transaction_time.date() == external.transaction_time.date():
            return MatchResult(external, candidate, MatchLevel.STRONG, "金额、日期、收支方向一致")
    for candidate in candidates:
        days = abs((candidate.transaction_time.date() - external.transaction_time.date()).days)
        if days <= 1:
            return MatchResult(external, candidate, MatchLevel.MEDIUM, f"金额、收支方向一致，日期相差 {days} 天")
    return MatchResult(external, None, MatchLevel.UNMATCHED, "未找到金额、日期和收支方向匹配的钱迹流水")


def _build_note(transaction: TransactionRecord) -> str:
    parts = [transaction.counterparty, transaction.description, f"来源:{_source_label(transaction)}"]
    return " ".join(part for part in parts if part)


def _source_label(transaction: TransactionRecord) -> str:
    if transaction.source.value.startswith("qianji"):
        return "qianji"
    return transaction.source.value
