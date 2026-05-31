from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from finance_core.models import (
    BalanceAccount,
    BalanceCheckResult,
    BalanceSnapshot,
    CashflowSummary,
    Direction,
    LiabilitySummary,
    MissingTransaction,
    MonthlyAlert,
    TransactionRecord,
)

_LIABILITY_KEYWORDS = ("欠款", "负债", "花呗", "白条", "月付")

EXCLUDED_SPENDING_TYPES = {"退款", "转账", "红包", "提现", "群收款"}
"""Special types that should not enter spending-by-category calculations."""


# ── Balance text parsing ───────────────────────────────────────────────────


def parse_balance_text(text: str) -> BalanceSnapshot:
    """Parse user-provided balance text into a ``BalanceSnapshot``.

    Raises:
        ValueError: If the text has duplicate accounts, missing total_assets,
            illegal amounts (negative, >2 decimal places, unparseable),
            unrecognized amount lines, or no valid balance entries.

    All error messages are sanitized — they never include original account
    names or raw amount text.
    """
    total_assets: Decimal | None = None
    asset_accounts: list[BalanceAccount] = []
    liability_accounts: list[BalanceAccount] = []
    seen_names: set[str] = set()

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # Split on : or ：
        match = re.split(r"[:：]", line, maxsplit=1)
        if len(match) != 2:
            # Check if line looks like it contains amount data → malformed
            if _looks_like_amount_line(line):
                raise ValueError("余额文本存在无法识别的金额行")
            continue

        name = match[0].strip()
        amount_text = match[1].strip()

        if not name:
            continue
        if not amount_text:
            # Title line — ignore
            continue

        # Parse amount (raises sanitized ValueError on bad input)
        amount = _parse_balance_amount(amount_text)

        # Check for duplicate account names — sanitized message
        if name in seen_names:
            raise ValueError("余额文本存在重复账户")
        seen_names.add(name)

        # Classify
        if name == "总资产":
            total_assets = amount
            continue
        elif _is_liability(name):
            liability_accounts.append(
                BalanceAccount(name=name, amount=amount, kind="liability")
            )
        else:
            asset_accounts.append(
                BalanceAccount(name=name, amount=amount, kind="asset")
            )

    if total_assets is None:
        raise ValueError("余额文本缺少总资产")

    return BalanceSnapshot(
        total_assets=total_assets,
        asset_accounts=asset_accounts,
        liability_accounts=liability_accounts,
    )


def _looks_like_amount_line(line: str) -> bool:
    """Check if a line might contain malformed amount data.

    A line is suspicious if it contains digits (amount-like) but
    doesn't match the ``名称: 金额`` format.
    """
    return bool(re.search(r"\d", line))


def _parse_balance_amount(text: str) -> Decimal:
    """Parse an amount from balance text, supporting commas and whitespace.

    Raises:
        ValueError: With sanitized messages (never including raw input).
    """
    # Remove commas and whitespace
    normalized = text.replace(",", "").strip()
    try:
        amount = Decimal(normalized)
    except InvalidOperation:
        raise ValueError("余额文本存在无法识别的金额")

    # Check max 2 decimal places
    if amount.as_tuple().exponent < -2:
        raise ValueError("余额金额最多支持 2 位小数")

    if amount < 0:
        raise ValueError("余额金额不能为负数")

    return amount


def _is_liability(name: str) -> bool:
    """Check if an account name indicates a liability."""
    for keyword in _LIABILITY_KEYWORDS:
        if keyword in name:
            return True
    return False


# ── Balance input loading ──────────────────────────────────────────────────


def load_balance_input(
    balance_text: str | None = None,
    balance_file: str | Path | None = None,
) -> BalanceSnapshot | None:
    """Load balance input from CLI parameters, handling mutual exclusion.

    Args:
        balance_text: Raw balance text from ``--balance-text``.
        balance_file: Path to a balance text file from ``--balance-file``.

    Returns:
        ``BalanceSnapshot`` if balance input was provided, ``None`` otherwise.

    Raises:
        ValueError: If both ``balance_text`` and ``balance_file`` are provided,
            if the file does not exist or is not readable, or if parsing fails.
    """
    if balance_text is not None and balance_file is not None:
        raise ValueError("--balance-text 和 --balance-file 不能同时传入")

    if balance_text is not None:
        return parse_balance_text(balance_text)

    if balance_file is not None:
        path = Path(balance_file)
        if not path.exists():
            raise ValueError(f"余额文件不存在")
        if not path.is_file():
            raise ValueError(f"余额文件路径不是文件")
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            raise ValueError(f"余额文件无法读取")
        return parse_balance_text(text)

    return None


# ── Balance check ──────────────────────────────────────────────────────────


def build_balance_check(
    snapshot: BalanceSnapshot | None,
    qianji_transactions: list[TransactionRecord],
    missing_transactions: list[MissingTransaction],
) -> BalanceCheckResult:
    """Compute balance check result by comparing reported total against
    an independent ledger estimate.

    The **ledger estimate** is built from the sum of individual asset
    account amounts listed in the snapshot, plus the total of missing
    transactions (expenses not yet recorded in the ledger).  This gives
    a meaningful cross-check: the user's individually listed accounts
    should add up to their stated total assets (after adjusting for
    unrecorded expenses).

    When no individual asset accounts are listed, the estimate falls
    back to ``total_assets - missing_total`` (a weaker self-consistent
    check that cannot produce ``mismatch``).
    """
    if snapshot is None:
        return BalanceCheckResult(
            provided=False,
            total_assets=None,
            ledger_assets_estimate=None,
            difference=None,
            status="not_provided",
        )

    missing_total = sum(
        (m.transaction.amount for m in missing_transactions), Decimal("0.00")
    )

    # Individual asset account sum from the snapshot
    asset_accounts_sum = sum(
        (a.amount for a in snapshot.asset_accounts), Decimal("0.00")
    )

    if asset_accounts_sum > Decimal("0.00"):
        # Independent estimate: individual accounts + unrecorded expenses
        # The user listed specific account balances; they should sum to
        # total_assets (after accounting for missing transactions).
        ledger_estimate = asset_accounts_sum + missing_total
    else:
        # Fallback: no individual accounts to cross-check against.
        # Use a weaker self-consistent estimate that cannot reach mismatch.
        ledger_estimate = snapshot.total_assets - missing_total

    difference = snapshot.total_assets - ledger_estimate

    # Status determination — uses the same thresholds from the spec
    if abs(difference) <= Decimal("1.00"):
        status = "ok"
    elif abs(difference) <= (missing_total + Decimal("10.00")):
        status = "warning"
    else:
        status = "mismatch"

    return BalanceCheckResult(
        provided=True,
        total_assets=snapshot.total_assets,
        ledger_assets_estimate=ledger_estimate,
        difference=difference,
        status=status,
    )


# ── Liability summary ──────────────────────────────────────────────────────


def build_liability_summary(snapshot: BalanceSnapshot | None) -> LiabilitySummary:
    """Summarize liabilities from the balance snapshot."""
    if snapshot is None or not snapshot.liability_accounts:
        return LiabilitySummary(
            provided=snapshot is not None,
            total_liabilities=Decimal("0.00"),
            count=0,
        )

    total = sum((a.amount for a in snapshot.liability_accounts), Decimal("0.00"))
    return LiabilitySummary(
        provided=True,
        total_liabilities=total,
        count=len(snapshot.liability_accounts),
    )


# ── Cashflow summary ───────────────────────────────────────────────────────


def build_cashflow_summary(
    qianji_transactions: list[TransactionRecord],
    missing_transactions: list[MissingTransaction],
) -> CashflowSummary:
    """Compute monthly cashflow from Qianji records and missing transactions."""
    income_total = sum(
        (
            r.amount
            for r in qianji_transactions
            if r.direction is Direction.INCOME
        ),
        Decimal("0.00"),
    )
    expense_total = sum(
        (
            r.amount
            for r in qianji_transactions
            if r.direction is Direction.EXPENSE
        ),
        Decimal("0.00"),
    )
    missing_expense_total = sum(
        (m.transaction.amount for m in missing_transactions), Decimal("0.00")
    )
    net_cashflow = income_total - expense_total - missing_expense_total

    return CashflowSummary(
        income_total=income_total,
        expense_total=expense_total,
        missing_expense_total=missing_expense_total,
        net_cashflow=net_cashflow,
    )


def build_saving_rate(cashflow: CashflowSummary) -> dict:
    """Compute saving rate from cashflow summary.

    Returns a dict with ``available`` (bool) and ``rate`` (str or None).
    """
    if cashflow.income_total == Decimal("0.00"):
        return {"available": False, "rate": None}
    rate = (cashflow.net_cashflow / cashflow.income_total * Decimal("100")).quantize(
        Decimal("0.01")
    )
    return {"available": True, "rate": str(rate)}


# ── Spending by category ───────────────────────────────────────────────────


def build_spending_by_category(
    qianji_transactions: list[TransactionRecord],
    missing_transactions: list[MissingTransaction],
) -> list[dict]:
    """Aggregate spending by category, merging recorded and missing expenses.

    Excludes special types: 退款, 转账, 红包, 提现, 群收款 and 不计收支.
    """
    from collections import defaultdict

    category_amounts: dict[str, Decimal] = defaultdict(Decimal)
    category_counts: dict[str, int] = defaultdict(int)

    # Qianji recorded expenses
    for t in qianji_transactions:
        if t.direction is not Direction.EXPENSE:
            continue
        if t.special_type in EXCLUDED_SPENDING_TYPES:
            continue
        cat = t.category if t.category else "待分类"
        category_amounts[cat] += t.amount
        category_counts[cat] += 1

    # Missing transactions
    for m in missing_transactions:
        cat = m.suggested_qianji_category if m.suggested_qianji_category else "待分类"
        category_amounts[cat] += m.transaction.amount
        category_counts[cat] += 1

    total_spending = sum(category_amounts.values(), Decimal("0.00"))

    # Build sorted result
    sorted_categories = sorted(
        category_amounts.items(), key=lambda x: x[1], reverse=True
    )

    result: list[dict] = []
    for cat, amount in sorted_categories:
        ratio = (
            (amount / total_spending * Decimal("100")).quantize(Decimal("0.01"))
            if total_spending > 0
            else Decimal("0.00")
        )
        result.append(
            {
                "category": cat,
                "amount": str(amount),
                "count": category_counts[cat],
                "ratio": str(ratio),
            }
        )

    return result


# ── Monthly alerts ─────────────────────────────────────────────────────────


def build_monthly_alerts(
    balance_check: BalanceCheckResult,
    liability_summary: LiabilitySummary,
    cashflow: CashflowSummary,
    qianji_transactions: list[TransactionRecord],
    missing_transactions: list[MissingTransaction],
    spending_by_category: list[dict],
) -> list[MonthlyAlert]:
    """Generate monthly alerts based on reconciliation results."""
    alerts: list[MonthlyAlert] = []

    # 1. Balance difference
    if balance_check.status in ("warning", "mismatch"):
        alerts.append(
            MonthlyAlert(
                level="warning",
                code="balance_difference",
                message="总资产与账本估算存在差异",
            )
        )

    # 2. Missing transactions present
    if len(missing_transactions) > 0:
        alerts.append(
            MonthlyAlert(
                level="warning",
                code="missing_transactions_present",
                message=f"存在 {len(missing_transactions)} 笔疑似漏记流水",
            )
        )

    # 3. Liabilities present
    if liability_summary.total_liabilities > Decimal("0.00"):
        alerts.append(
            MonthlyAlert(
                level="info",
                code="liabilities_present",
                message=f"当前负债合计 {liability_summary.total_liabilities:.2f} 元",
            )
        )

    # 4. Large single expense (>20% of total expense, >= 100.00)
    total_expense = cashflow.expense_total + cashflow.missing_expense_total
    if total_expense > Decimal("0.00"):
        # Find max single expense from Qianji + missing
        max_expense = Decimal("0.00")
        for t in qianji_transactions:
            if t.direction is Direction.EXPENSE and t.amount > max_expense:
                max_expense = t.amount
        for m in missing_transactions:
            if m.transaction.amount > max_expense:
                max_expense = m.transaction.amount

        ratio = max_expense / total_expense
        if ratio > Decimal("0.20") and max_expense >= Decimal("100.00"):
            alerts.append(
                MonthlyAlert(
                    level="info",
                    code="large_single_expense",
                    message=f"存在单笔大额支出 {max_expense:.2f} 元，占当月总支出 {(ratio * 100).quantize(Decimal('0.01'))}%",
                )
            )

    # 5. Unclassified spending
    for entry in spending_by_category:
        if entry["category"] == "待分类" and Decimal(entry["amount"]) > 0:
            alerts.append(
                MonthlyAlert(
                    level="info",
                    code="uncategorized_spending",
                    message=f"有待分类支出 {entry['amount']} 元",
                )
            )
            break

    return alerts
