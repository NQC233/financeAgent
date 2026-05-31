from __future__ import annotations

import re
from datetime import timedelta

from finance_core.models import (
    AccountMappingResult,
    CategorySuggestion,
    Direction,
    MatchLevel,
    MatchResult,
    RulesConfig,
    TransactionRecord,
    WeakMatchCandidate,
)

# ── Stop words filtered during weak-match keyword extraction ──────────
_STOP_WORDS = {"支付", "付款", "消费", "订单", "交易", "商户", "商家", "商品", "收款", "/"}


def map_account(transaction: TransactionRecord, config: RulesConfig) -> AccountMappingResult:
    """Resolve a suggested Qianji account for a transaction.

    Priority order:
        1. exact match on ``source:original_payment_method``
        2. contains match (keyword in original payment method, first in config order)
        3. source default
        4. global default
    """
    source_key = transaction.source.value
    payment_method = transaction.account_name.strip()

    # 1. Exact match
    exact_key = f"{source_key}:{payment_method}"
    if exact_key in config.exact_accounts:
        return AccountMappingResult(
            account=config.exact_accounts[exact_key],
            match_type="exact",
        )

    # 2. Contains match (first wins)
    for rule in config.contains_accounts:
        if rule.get("source", "") == source_key and rule.get("keyword", "") in payment_method:
            return AccountMappingResult(
                account=rule["account"],
                match_type="contains",
            )

    # 3. Source default
    if source_key in config.source_defaults:
        return AccountMappingResult(
            account=config.source_defaults[source_key],
            match_type="source_default",
        )

    # 4. Global default
    return AccountMappingResult(
        account=config.default_account,
        match_type="fallback_default",
    )


def suggest_category(transaction: TransactionRecord, config: RulesConfig) -> CategorySuggestion:
    """Suggest a Qianji category based on keyword matching.

    Searches the combined text of counterparty, description, category, and
    raw category fields. Rules are checked in config order; the first match wins.
    """
    search_text = " ".join(
        part
        for part in [
            transaction.counterparty,
            transaction.description,
            transaction.category,
            str(transaction.raw_data.get("交易分类", "")),
            str(transaction.raw_data.get("商品说明", "")),
            str(transaction.raw_data.get("备注", "")),
        ]
        if part
    )

    for rule in config.category_rules:
        keywords = rule.get("keywords", [])
        if not isinstance(keywords, list):
            continue
        for kw in keywords:
            if kw and kw in search_text:
                return CategorySuggestion(
                    category=rule.get("category", "待分类"),
                    subcategory=rule.get("subcategory", ""),
                    matched_keyword=kw,
                )

    # Fallback
    return CategorySuggestion(
        category="待分类",
        subcategory="",
        matched_keyword="",
    )


def resolve_special_policy(transaction: TransactionRecord, config: RulesConfig) -> str:
    """Return the special flow policy for a transaction.

    Returns one of: ``exclude_missing``, ``report_only``, ``include_expense``.
    Unconfigured special types default to ``report_only``.
    """
    policy = config.special_flow_policy.get(transaction.special_type, "report_only")
    if policy not in {"exclude_missing", "report_only", "include_expense"}:
        return "report_only"
    return policy


def find_weak_match_candidates(
    external: TransactionRecord,
    qianji_transactions: list[TransactionRecord],
    config: RulesConfig,
) -> list[WeakMatchCandidate]:
    """Find weak-match candidates for a single external transaction.

    Conditions (all must be met):
        - Amount must be exactly equal
        - Direction must be the same
        - Date difference ≤ ``weak_match_max_days``
        - There exists a common keyword of length ≥ ``weak_match_min_keyword_length``
          after stripping stop words
    """
    if config.weak_match_mode == "off":
        return []

    max_days = config.weak_match_max_days
    min_len = config.weak_match_min_keyword_length

    external_keywords = _extract_keywords(external, min_len)

    candidates: list[WeakMatchCandidate] = []
    for qj in qianji_transactions:
        if qj.amount != external.amount:
            continue
        if qj.direction is not external.direction:
            continue
        days = abs((qj.transaction_time.date() - external.transaction_time.date()).days)
        if days > max_days:
            continue

        qianji_keywords = _extract_keywords(qj, min_len)
        common = external_keywords & qianji_keywords
        if not common:
            continue

        candidates.append(
            WeakMatchCandidate(
                external=external,
                qianji=qj,
                reason=(
                    f"金额一致、收支方向一致、日期相差 {days} 天、"
                    f"共同关键词: {', '.join(sorted(common))}"
                ),
            )
        )

    return candidates


def _extract_keywords(transaction: TransactionRecord, min_length: int) -> set[str]:
    """Extract normalized keywords from transaction text fields, filtering stop words."""
    text = " ".join(
        part
        for part in [
            transaction.counterparty,
            transaction.description,
            transaction.category,
            transaction.subcategory,
        ]
        if part
    )

    # Normalize: lower-cased, split on non-alphanumeric (keeping CJK chars)
    tokens = re.split(r"[^\w]+", text.lower())
    result: set[str] = set()
    for token in tokens:
        t = token.strip()
        if len(t) >= min_length and t not in _STOP_WORDS:
            result.add(t)
    return result


def build_default_rules_config() -> RulesConfig:
    """Return a RulesConfig populated with built-in defaults."""
    return RulesConfig()
