from __future__ import annotations

from finance_core.models import (
    Direction,
    MatchLevel,
    MatchResult,
    MissingTransaction,
    RulesConfig,
    TransactionRecord,
)
from finance_core.rules import (
    find_weak_match_candidates,
    map_account,
    resolve_special_policy,
    suggest_category,
)

EXCLUDED_MISSING_TYPES = {"退款", "转账", "红包", "提现", "群收款"}


def reconcile_transactions(
    qianji_transactions: list[TransactionRecord],
    external_transactions: list[TransactionRecord],
    config: RulesConfig | None = None,
) -> list[MatchResult]:
    """Reconcile external transactions against Qianji records.

    For each external transaction, attempt strong → medium → weak match.
    Returns one ``MatchResult`` per external transaction.
    """
    if config is None:
        config = RulesConfig()

    results: list[MatchResult] = []
    for external in external_transactions:
        result = _match_one_with_config(qianji_transactions, external, config)
        results.append(result)
    return results


def find_missing_transactions(
    qianji_transactions: list[TransactionRecord],
    external_transactions: list[TransactionRecord],
    config: RulesConfig | None = None,
) -> list[MissingTransaction]:
    """Identify external transactions that should appear in the missing CSV.

    A transaction is considered missing when:
        - It is not strongly or medium matched
        - Weak matches only count if ``weak_match_mode == "confirm"``
        - Direction is EXPENSE (or INCOME for ``include_expense`` special types)
        - Special flow policy allows it (not ``exclude_missing`` or ``report_only``)
    """
    if config is None:
        config = RulesConfig()

    matches = reconcile_transactions(qianji_transactions, external_transactions, config)

    results: list[MissingTransaction] = []
    for match in matches:
        transaction = match.external

        # Already matched via strong/medium/confirmed-weak → skip
        if match.level is MatchLevel.STRONG or match.level is MatchLevel.MEDIUM:
            continue
        if match.level is MatchLevel.WEAK and config.weak_match_mode == "confirm":
            continue

        # Normal consumption: always eligible for missing if unmatched expense
        if transaction.special_type == "普通消费":
            if transaction.direction is not Direction.EXPENSE:
                continue
        else:
            # Apply special flow policy for actual special types
            policy = resolve_special_policy(transaction, config)
            if policy in ("exclude_missing", "report_only"):
                continue
            # For include_expense: only expense transactions
            if policy == "include_expense" and transaction.direction is not Direction.EXPENSE:
                continue

        # Use rules for account and category suggestions
        account_result = map_account(transaction, config)
        category_result = suggest_category(transaction, config)

        results.append(
            MissingTransaction(
                transaction=transaction,
                suggested_qianji_category=category_result.category,
                suggested_qianji_subcategory=category_result.subcategory,
                suggested_account=account_result.account,
                suggested_note=_build_note(transaction, account_result, category_result),
            )
        )

    return results


def _match_one_with_config(
    qianji_transactions: list[TransactionRecord],
    external: TransactionRecord,
    config: RulesConfig,
) -> MatchResult:
    """Match a single external transaction with config-aware weak matching."""
    # ── Strong match: same amount, direction, date ───────────────────
    candidates = [
        item
        for item in qianji_transactions
        if item.amount == external.amount and item.direction is external.direction
    ]
    for candidate in candidates:
        if candidate.transaction_time.date() == external.transaction_time.date():
            return MatchResult(
                external, candidate, MatchLevel.STRONG, "金额、日期、收支方向一致"
            )

    # ── Medium match: same amount, direction, date diff ≤ 1 day ──────
    for candidate in candidates:
        days = abs((candidate.transaction_time.date() - external.transaction_time.date()).days)
        if days <= 1:
            return MatchResult(
                external, candidate, MatchLevel.MEDIUM,
                f"金额、收支方向一致，日期相差 {days} 天",
            )

    # ── Weak match: candidates from keyword intersection ─────────────
    if config.weak_match_mode != "off":
        weak_candidates = find_weak_match_candidates(external, qianji_transactions, config)
        wc_list = [
            {"external": wc.external, "qianji": wc.qianji, "reason": wc.reason}
            for wc in weak_candidates
        ]
        if weak_candidates and config.weak_match_mode == "confirm":
            best = weak_candidates[0]
            return MatchResult(
                external, best.qianji, MatchLevel.WEAK, best.reason,
                weak_match_candidates=wc_list,
            )
        elif weak_candidates:
            # suggest_only: still report as unmatched but note weak candidates
            return MatchResult(
                external,
                None,
                MatchLevel.UNMATCHED,
                f"未匹配，但发现 {len(weak_candidates)} 个弱匹配候选",
                weak_match_candidates=wc_list,
            )

    return MatchResult(
        external, None, MatchLevel.UNMATCHED,
        "未找到金额、日期和收支方向匹配的钱迹流水",
    )


def _build_note(
    transaction: TransactionRecord,
    account_result=None,
    category_result=None,
) -> str:
    parts = [transaction.counterparty, transaction.description, f"来源:{_source_label(transaction)}"]
    return " ".join(part for part in parts if part)


def _source_label(transaction: TransactionRecord) -> str:
    if transaction.source.value.startswith("qianji"):
        return "qianji"
    return transaction.source.value
