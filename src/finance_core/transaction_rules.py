"""Spec 3.5: Credit account, repayment transfer, and fee classification rules.

This module provides the core classification logic that determines how each
external transaction should be treated during reconciliation — whether it
should enter the missing-import CSV, be reported only, or be excluded entirely.
"""

from __future__ import annotations

from decimal import Decimal

from finance_core.models import (
    Direction,
    RulesConfig,
    SourceType,
    TransactionRecord,
    TransactionTreatment,
)


def classify_transaction_treatment(
    transaction: TransactionRecord,
    config: RulesConfig,
    is_external: bool = True,
) -> TransactionTreatment:
    """Classify how a transaction should be treated in reconciliation.

    Args:
        transaction: The transaction to classify.
        config: Rules configuration.
        is_external: True if from an external source (wechat/alipay),
            False if from Qianji.

    Returns:
        A ``TransactionTreatment`` with the classification result.
    """
    # ── 1. Zero-amount external transactions ──────────────────────────
    if is_external and is_zero_amount_external(transaction):
        policy = config.zero_amount_policy.get("external_zero_amount", "report_only")
        if policy == "exclude":
            return TransactionTreatment(
                treatment_type="zero_amount",
                reason="外部 0 元流水，按策略完全排除",
            )
        elif policy == "include":
            return TransactionTreatment(
                treatment_type="zero_amount",
                suggested_account=_get_default_account(transaction, config),
                reason="外部 0 元流水，按策略参与正常匹配",
            )
        else:
            # report_only (default)
            return TransactionTreatment(
                treatment_type="zero_amount",
                reason="外部 0 元流水，仅报告不进入疑似漏记",
            )

    # ── 2. Credit repayment (repayment keywords) ──────────────────────
    if is_credit_repayment(transaction, config):
        return TransactionTreatment(
            treatment_type="credit_repayment",
            reason="识别为信用账户还款转账",
        )

    # ── 3. Fee expense ────────────────────────────────────────────────
    # Skip fee check for special types where remarks may contain embedded
    # fee info that describes the fee component rather than the transaction
    # itself (e.g. 提现 remark "服务费¥0.90" is about the fee, not the txn).
    if not _is_non_fee_special_type(transaction) and is_fee_expense(transaction, config):
        return TransactionTreatment(
            treatment_type="fee_expense",
            suggested_account=_get_default_account(transaction, config),
            suggested_category=config.transfer_rules.get("fee_category", "手续费"),
            suggested_subcategory=config.transfer_rules.get("fee_subcategory", ""),
            reason="识别为转账手续费支出",
        )

    # ── 4. Huabei delayed (waiting for confirmation) ──────────────────
    if is_huabei_transaction(transaction, config) and is_delayed_credit_transaction(
        transaction, config
    ):
        return TransactionTreatment(
            treatment_type="delayed_credit",
            reason="花呗延期入账/等待确认收货流水，仅报告不补录",
        )

    # ── 5. Manual source (baitiao / meituan monthly) ──────────────────
    if _is_manual_source_transaction(transaction, config):
        return TransactionTreatment(
            treatment_type="manual_source",
            reason="白条/月付消费以钱迹手动账为准，不自动补录",
        )

    # ── 6. Transfer candidate (slash direction or keywords) ───────────
    if is_transfer_candidate(transaction, config):
        return TransactionTreatment(
            treatment_type="transfer_candidate",
            reason="识别为转账候选，需人工确认",
        )

    # ── 7. Huabei confirmed expense ───────────────────────────────────
    if is_huabei_transaction(transaction, config):
        huabei_account = config.credit_accounts["accounts"].get("huabei", "花呗")
        return TransactionTreatment(
            treatment_type="normal_expense",
            suggested_account=huabei_account,
            reason="花呗已确认消费",
        )

    # ── 8. Default: normal expense ────────────────────────────────────
    return TransactionTreatment(
        treatment_type="normal_expense",
        suggested_account="",
        suggested_category="",
        suggested_subcategory="",
        reason="普通消费",
    )


def is_zero_amount_external(transaction: TransactionRecord) -> bool:
    """Check if an external transaction has zero amount."""
    return transaction.amount == Decimal("0.00")


def is_credit_repayment(
    transaction: TransactionRecord, config: RulesConfig
) -> bool:
    """Check if a transaction is a credit account repayment.

    Searches counterparty, description, category, and raw data fields
    for repayment keywords from the config.
    """
    keywords = config.credit_accounts.get("repayment_keywords", [])
    if not keywords:
        return False

    search_text = _build_search_text(transaction)
    for kw in keywords:
        if kw and kw in search_text:
            return True
    return False


def is_fee_expense(
    transaction: TransactionRecord, config: RulesConfig
) -> bool:
    """Check if a transaction is a transfer fee expense.

    Must match fee keywords AND have a positive amount.
    """
    if transaction.amount <= Decimal("0.00"):
        return False

    keywords = config.transfer_rules.get("fee_keywords", [])
    if not keywords:
        return False

    search_text = _build_search_text(transaction)
    for kw in keywords:
        if kw and kw in search_text:
            return True
    return False


def is_huabei_transaction(
    transaction: TransactionRecord, config: RulesConfig
) -> bool:
    """Check if a transaction involves Huabei (花呗).

    Checks the account_name (payment method) and text fields for
    the huabei keyword.
    """
    huabei_keyword = "花呗"
    # Check payment method / account name
    if huabei_keyword in transaction.account_name:
        return True
    # Also check text fields (for wechat transactions that may mention huabei)
    search_text = _build_search_text(transaction)
    return huabei_keyword in search_text


def is_delayed_credit_transaction(
    transaction: TransactionRecord, config: RulesConfig
) -> bool:
    """Check if a credit transaction is delayed (waiting for confirmation).

    Searches for delayed keywords like 等待确认收货, 待入账, 先用后付.
    """
    keywords = config.credit_accounts.get("delayed_keywords", [])
    if not keywords:
        return False

    search_text = _build_search_text(transaction)
    for kw in keywords:
        if kw and kw in search_text:
            return True
    return False


def is_transfer_candidate(
    transaction: TransactionRecord, config: RulesConfig
) -> bool:
    """Check if a transaction is a transfer candidate.

    Conditions (any one triggers):
        - WeChat slash direction (NEUTRAL) with slash_direction_as_transfer_candidate enabled
        - Transfer keywords found in text fields
    """
    # Slash direction check (wechat only)
    if (
        config.transfer_rules.get("slash_direction_as_transfer_candidate", True)
        and transaction.source is SourceType.WECHAT
        and transaction.direction is Direction.NEUTRAL
    ):
        return True

    # Transfer keywords check
    keywords = config.transfer_rules.get("transfer_keywords", [])
    if not keywords:
        return False

    search_text = _build_search_text(transaction)
    for kw in keywords:
        if kw and kw in search_text:
            return True

    return False


def _is_manual_source_transaction(
    transaction: TransactionRecord, config: RulesConfig
) -> bool:
    """Check if a transaction belongs to a manual-only credit source.

    Manual sources (baitiao, meituan monthly) should not be auto-imported
    from external bills; they rely on manual Qianji recording.
    """
    manual_sources = config.credit_accounts.get("manual_sources", [])
    if not manual_sources:
        return False

    # Check account names for manual source keywords
    account_names = config.credit_accounts.get("accounts", {})
    search_text = _build_search_text(transaction)

    for source_key in manual_sources:
        account_name = account_names.get(source_key, "")
        if account_name and account_name in search_text:
            return True
        if account_name and account_name in transaction.account_name:
            return True

    return False


def _get_default_account(
    transaction: TransactionRecord, config: RulesConfig
) -> str:
    """Get the default account for a transaction based on source defaults."""
    source_key = transaction.source.value
    if source_key in config.source_defaults:
        return config.source_defaults[source_key]
    return config.default_account


def _is_non_fee_special_type(transaction: TransactionRecord) -> bool:
    """Check if the transaction's special_type indicates it's a non-fee flow.

    For special types like 提现 (withdrawal), 转账 (transfer), 红包 (red packet),
    etc., fee keywords found in remarks (e.g. "服务费¥0.90") describe the fee
    component of the transaction rather than indicating the transaction itself
    is a fee.  These should not trigger ``fee_expense`` classification.
    """
    return transaction.special_type in _NON_FEE_SPECIAL_TYPES


_NON_FEE_SPECIAL_TYPES: frozenset[str] = frozenset({
    "提现",
    "转账",
    "红包",
    "群收款",
    "退款",
})


def _build_search_text(transaction: TransactionRecord) -> str:
    """Build a combined search text from all relevant transaction fields."""
    parts = [
        transaction.counterparty,
        transaction.description,
        transaction.category,
        transaction.subcategory,
        transaction.account_name,
        str(transaction.raw_data.get("交易分类", "")),
        str(transaction.raw_data.get("商品说明", "")),
        str(transaction.raw_data.get("备注", "")),
        str(transaction.raw_data.get("交易类型", "")),
        str(transaction.raw_data.get("交易状态", "")),
        str(transaction.raw_data.get("收/付款方式", "")),
        str(transaction.raw_data.get("当前状态", "")),
    ]
    return " ".join(part for part in parts if part and part != "/")
