from __future__ import annotations

from datetime import datetime

from finance_core.models import TransactionRecord


def parse_month(month_str: str) -> tuple[datetime, datetime]:
    """Parse ``YYYY-MM`` string into (month_start, next_month_start) boundaries.

    Returns start (first day 00:00:00) and end (next month first day 00:00:00).
    The filter uses ``start <= time < end``.
    """
    if not isinstance(month_str, str) or not month_str:
        raise ValueError(f"月份格式错误，需要 YYYY-MM：{month_str!r}")

    try:
        year_str, month_part = month_str.split("-", 1)
    except ValueError:
        raise ValueError(f"月份格式错误，需要 YYYY-MM：{month_str!r}")

    if len(year_str) != 4 or len(month_part) != 2:
        raise ValueError(f"月份格式错误，需要 YYYY-MM：{month_str!r}")

    try:
        year = int(year_str)
        month = int(month_part)
    except ValueError:
        raise ValueError(f"月份格式错误，需要 YYYY-MM：{month_str!r}")

    if month < 1 or month > 12:
        raise ValueError(f"月份格式错误，需要 YYYY-MM：{month_str!r}")

    start = datetime(year, month, 1)
    if month == 12:
        end = datetime(year + 1, 1, 1)
    else:
        end = datetime(year, month + 1, 1)

    return start, end


def filter_transactions_by_month(
    records: list[TransactionRecord], month: str
) -> list[TransactionRecord]:
    """Keep only records whose ``transaction_time`` falls within the target month."""
    start, end = parse_month(month)
    return [r for r in records if start <= r.transaction_time < end]
