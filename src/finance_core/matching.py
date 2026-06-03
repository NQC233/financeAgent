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
from finance_core.transaction_rules import classify_transaction_treatment

EXCLUDED_MISSING_TYPES = {"退款", "转账", "红包", "提现", "群收款"}

# Treatment types that should NOT enter the missing-import CSV
_NON_MISSING_TREATMENTS = {
    "delayed_credit",
    "credit_repayment",
    "transfer_candidate",
    "zero_amount",
    "manual_source",
}


def reconcile_transactions(
    qianji_transactions: list[TransactionRecord],
    external_transactions: list[TransactionRecord],
    config: RulesConfig | None = None,
) -> list[MatchResult]:
    """Reconcile external transactions against Qianji records with one-to-one matching.

    For each external transaction, attempt strong → medium → weak match
    against **all** Qianji records.  If the best-matching Qianji record has
    already been claimed by a previous external transaction, the result is
    converted to UNMATCHED with a reason indicating the duplicate was
    prevented.  Callers can count such results via
    ``"已被其他外部流水占用" in result.reason``.
    """
    if config is None:
        config = RulesConfig()

    # Track which Qianji transactions have already been matched
    used_qianji_ids: set[int] = set()
    results: list[MatchResult] = []

    for external in external_transactions:
        # Match against ALL Qianji records (not pre-filtered) so we can
        # detect when an external *would have* matched an already-claimed one.
        result = _match_one_with_config(qianji_transactions, external, config)

        if result.qianji is not None and result.level in (
            MatchLevel.STRONG,
            MatchLevel.MEDIUM,
            MatchLevel.WEAK,
        ):
            qj_id = id(result.qianji)
            if qj_id not in used_qianji_ids:
                used_qianji_ids.add(qj_id)
            else:
                # This Qianji record was already claimed — prevent duplicate
                result = MatchResult(
                    external,
                    None,
                    MatchLevel.UNMATCHED,
                    "匹配的钱迹流水已被其他外部流水占用",
                    weak_match_candidates=result.weak_match_candidates,
                )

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
        - Spec 3.5: treatment type allows it (not delayed_credit, credit_repayment, etc.)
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

        # ── Spec 3.5: classify treatment ───────────────────────────────
        treatment = classify_transaction_treatment(transaction, config, is_external=True)

        # Non-missing treatments: skip entirely
        if treatment.treatment_type in _NON_MISSING_TREATMENTS:
            continue

        # Zero amount with "include" policy: enter normal flow
        if treatment.treatment_type == "zero_amount":
            # Only include if policy is "include"
            policy = config.zero_amount_policy.get("external_zero_amount", "report_only")
            if policy != "include":
                continue
            # Fall through to normal processing

        # ── Legacy special flow policy (for backwards compatibility) ──
        if transaction.special_type != "普通消费":
            policy = resolve_special_policy(transaction, config)
            if policy in ("exclude_missing", "report_only"):
                continue
            if policy == "include_expense" and transaction.direction is not Direction.EXPENSE:
                continue

        # Normal consumption: always eligible for missing if unmatched expense
        if transaction.special_type == "普通消费" and treatment.treatment_type == "normal_expense":
            if transaction.direction is not Direction.EXPENSE:
                continue
        elif (
            transaction.special_type == "普通消费"
            and treatment.treatment_type == "fee_expense"
        ):
            # Fee expense: use treatment's suggested category/account
            pass
        elif transaction.special_type != "普通消费":
            # Already handled by special flow policy above
            pass

        # ── Build MissingTransaction with treatment-aware suggestions ──
        suggested_account = treatment.suggested_account
        suggested_category = treatment.suggested_category
        suggested_subcategory = treatment.suggested_subcategory

        # If treatment didn't provide account, fall back to account mapping
        if not suggested_account:
            account_result = map_account(transaction, config)
            suggested_account = account_result.account

        # If treatment didn't provide category, fall back to category suggestion
        if not suggested_category:
            category_result = suggest_category(transaction, config)
            suggested_category = category_result.category
            suggested_subcategory = category_result.subcategory

        results.append(
            MissingTransaction(
                transaction=transaction,
                suggested_qianji_category=suggested_category,
                suggested_qianji_subcategory=suggested_subcategory,
                suggested_account=suggested_account,
                suggested_note=_build_note(transaction),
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


def _build_note(transaction: TransactionRecord) -> str:
    parts = [transaction.counterparty, transaction.description, f"来源:{_source_label(transaction)}"]
    return " ".join(part for part in parts if part)


def _source_label(transaction: TransactionRecord) -> str:
    if transaction.source.value.startswith("qianji"):
        return "qianji"
    return transaction.source.value
