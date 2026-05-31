from __future__ import annotations

import csv
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Iterable

from openpyxl import load_workbook

from finance_core.models import Direction, SourceType, TransactionRecord

QIANJI_EXPORT_HEADERS = {"ID", "时间", "分类", "二级分类", "类型", "金额", "币种", "账户1", "账户2", "备注"}
# Qianji Pro adds extra fields — we accept them but don't require them
QIANJI_PRO_EXTRA_FIELDS = {
    "已报销", "手续费", "优惠券", "记账者", "账单标记", "标签", "账单图片", "关联账单",
}
QIANJI_TEMPLATE_HEADERS = {"时间", "分类", "二级分类", "类型", "金额", "账户1", "账户2", "备注", "账单标记"}
ALIPAY_HEADERS = {"交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态"}
WECHAT_HEADERS = {"交易时间", "交易类型", "交易对方", "商品", "收/支", "金额(元)", "支付方式", "当前状态"}


def detect_source(path: str | Path) -> SourceType:
    path = Path(path)
    if path.suffix.lower() == ".xlsx":
        headers, _ = _find_xlsx_header(path, WECHAT_HEADERS)
        if headers:
            return SourceType.WECHAT
        raise ValueError(f"无法识别 Excel 账单来源：{path.name}")

    rows = _read_csv_rows(path)
    for row in rows[:40]:
        header_set = set(_clean_headers(row))
        if QIANJI_EXPORT_HEADERS.issubset(header_set):
            return SourceType.QIANJI_EXPORT
        if ALIPAY_HEADERS.issubset(header_set):
            return SourceType.ALIPAY
        if QIANJI_TEMPLATE_HEADERS.issubset(header_set) and "ID" not in header_set:
            return SourceType.QIANJI_IMPORT_TEMPLATE

    raise ValueError(f"无法识别 CSV 账单来源：{path.name}")


def parse_bill_file(path: str | Path) -> list[TransactionRecord]:
    path = Path(path)
    source = detect_source(path)
    if source is SourceType.QIANJI_IMPORT_TEMPLATE:
        raise ValueError("钱迹导入模板不是流水文件，请使用 read_qianji_import_template")
    if source is SourceType.WECHAT:
        return _parse_wechat_xlsx(path)

    rows = _read_csv_rows(path)
    header_index, headers = _find_csv_header(rows, source)
    data_rows = rows[header_index + 1 :]
    records = []
    for row in data_rows:
        if not any(cell.strip() for cell in row):
            continue
        data = _row_to_dict(headers, row)
        if source is SourceType.QIANJI_EXPORT:
            records.append(_parse_qianji_export_row(data))
        elif source is SourceType.ALIPAY:
            records.append(_parse_alipay_row(data))
    return records


def _read_csv_rows(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise UnicodeDecodeError("csv", raw, 0, 1, "unsupported encoding")

    return list(csv.reader(text.splitlines()))


def _find_csv_header(rows: list[list[str]], source: SourceType) -> tuple[int, list[str]]:
    expected = {
        SourceType.QIANJI_EXPORT: QIANJI_EXPORT_HEADERS,
        SourceType.ALIPAY: ALIPAY_HEADERS,
        SourceType.QIANJI_IMPORT_TEMPLATE: QIANJI_TEMPLATE_HEADERS,
    }[source]

    for index, row in enumerate(rows):
        headers = _clean_headers(row)
        if expected.issubset(set(headers)):
            return index, headers
    raise ValueError(f"找不到 {source.value} 表头")


def _find_xlsx_header(path: Path, expected: set[str]) -> tuple[list[str], int]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    worksheet = workbook.active
    for index, row in enumerate(worksheet.iter_rows(values_only=True), start=1):
        headers = _clean_headers("" if value is None else str(value) for value in row)
        if expected.issubset(set(headers)):
            return headers, index
    return [], 0


def _parse_wechat_xlsx(path: Path) -> list[TransactionRecord]:
    headers, header_index = _find_xlsx_header(path, WECHAT_HEADERS)
    if not headers:
        raise ValueError("找不到微信账单表头")

    workbook = load_workbook(path, read_only=True, data_only=True)
    worksheet = workbook.active
    records = []
    for row in worksheet.iter_rows(min_row=header_index + 1, values_only=True):
        if not any(value is not None and str(value).strip() for value in row):
            continue
        data = _row_to_dict(headers, ["" if value is None else value for value in row])
        records.append(_parse_wechat_row(data))
    return records


def _parse_qianji_export_row(row: dict[str, object]) -> TransactionRecord:
    # Currency check — reject non-CNY
    currency = str(row.get("币种", "")).strip()
    if currency and currency != "CNY":
        raise ValueError("检测到暂不支持的币种")

    direction = _parse_direction(str(row.get("类型", "")))
    category = str(row.get("分类", "")).strip()
    description = str(row.get("备注", "")).strip()
    return TransactionRecord(
        source=SourceType.QIANJI_EXPORT,
        transaction_time=_parse_datetime(row.get("时间")),
        amount=_parse_amount(row.get("金额")),
        direction=direction,
        account_name=str(row.get("账户1", "")).strip(),
        counterparty="",
        category=category,
        subcategory=str(row.get("二级分类", "")).strip(),
        description=description,
        raw_data=dict(row),
        special_type=_classify_special(category, description, direction.qianji_label),
    )


def _parse_alipay_row(row: dict[str, object]) -> TransactionRecord:
    category = str(row.get("交易分类", "")).strip()
    description = str(row.get("商品说明", "")).strip() or str(row.get("备注", "")).strip()
    return TransactionRecord(
        source=SourceType.ALIPAY,
        transaction_time=_parse_datetime(row.get("交易时间")),
        amount=_parse_amount(row.get("金额")),
        direction=_parse_direction(str(row.get("收/支", ""))),
        account_name=str(row.get("收/付款方式", "")).strip(),
        counterparty=str(row.get("交易对方", "")).strip(),
        category=category,
        subcategory="",
        description=description,
        raw_data=dict(row),
        special_type=_classify_special(category, description, str(row.get("备注", ""))),
    )


def _parse_wechat_row(row: dict[str, object]) -> TransactionRecord:
    category = str(row.get("交易类型", "")).strip()
    description = str(row.get("商品", "")).strip()
    note = str(row.get("备注", "")).strip()
    if not description or description == "/":
        description = "" if note == "/" else note
    return TransactionRecord(
        source=SourceType.WECHAT,
        transaction_time=_parse_datetime(row.get("交易时间")),
        amount=_parse_amount(row.get("金额(元)")),
        direction=_parse_direction(str(row.get("收/支", ""))),
        account_name=str(row.get("支付方式", "")).strip(),
        counterparty=str(row.get("交易对方", "")).strip(),
        category=category,
        subcategory="",
        description=description,
        raw_data=dict(row),
        special_type=_classify_special(category, description, note),
    )


def _clean_headers(values: Iterable[object]) -> list[str]:
    return [str(value).strip() for value in values]


def _row_to_dict(headers: list[str], row: list[object]) -> dict[str, object]:
    result = {}
    for index, header in enumerate(headers):
        if not header:
            continue
        result[header] = row[index] if index < len(row) else ""
    return result


def _parse_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        return value.replace(microsecond=0)
    text = str(value).strip()
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%-m/%-d %H:%M"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    raise ValueError(f"无法解析时间：{text}")


def _parse_amount(value: object) -> Decimal:
    normalized = str(value).strip().replace("¥", "").replace(",", "")
    return Decimal(normalized).quantize(Decimal("0.01"))


def _parse_direction(value: str) -> Direction:
    stripped = value.strip()
    if stripped == "收入":
        return Direction.INCOME
    if stripped == "支出":
        return Direction.EXPENSE
    if stripped == "转账":
        return Direction.TRANSFER
    if stripped in {"不计收支", "/"}:
        return Direction.NEUTRAL
    raise ValueError(f"无法识别收支方向：{value}")


def _classify_special(*values: str) -> str:
    text = " ".join(value for value in values if value)
    for keyword in ("退款", "转账", "红包", "提现", "手续费", "群收款"):
        if keyword in text:
            return keyword
    return "普通消费"
