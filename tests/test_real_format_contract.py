from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook

from finance_core import (
    Direction,
    MatchLevel,
    SourceType,
    detect_source,
    export_qianji_import_csv,
    find_missing_transactions,
    parse_bill_file,
    read_qianji_import_template,
    reconcile_transactions,
)


SAMPLES = Path(__file__).resolve().parents[1] / "samples" / "sanitized"


def test_detects_real_qianji_and_alipay_csv_formats() -> None:
    assert detect_source(SAMPLES / "qianji_export.csv") is SourceType.QIANJI_EXPORT
    assert detect_source(SAMPLES / "alipay.csv") is SourceType.ALIPAY
    assert detect_source(SAMPLES / "qianji_import_template.csv") is SourceType.QIANJI_IMPORT_TEMPLATE


def test_parses_qianji_export_with_real_headers() -> None:
    records = parse_bill_file(SAMPLES / "qianji_export.csv")

    assert len(records) == 2
    assert records[0].source is SourceType.QIANJI_EXPORT
    assert records[0].transaction_time == datetime(2026, 5, 24, 12, 30)
    assert records[0].category == "商户消费"
    assert records[0].direction is Direction.EXPENSE
    assert records[0].amount == Decimal("25.50")
    assert records[0].account_name == "微信"
    assert records[0].description == "示例午餐"
    assert records[1].special_type == "退款"


def test_parses_alipay_csv_after_export_preamble() -> None:
    records = parse_bill_file(SAMPLES / "alipay.csv")

    assert len(records) == 2
    assert records[0].source is SourceType.ALIPAY
    assert records[0].direction is Direction.INCOME
    assert records[0].special_type == "退款"
    assert records[1].account_name == "招商银行储蓄卡"
    assert records[1].counterparty == "示例早餐店"
    assert records[1].description == "示例早餐"


def test_parses_wechat_xlsx_header_from_row_18(tmp_path: Path) -> None:
    path = tmp_path / "wechat.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["微信支付账单明细"])
    for _ in range(16):
        ws.append([])
    ws.append(["交易时间", "交易类型", "交易对方", "商品", "收/支", "金额(元)", "支付方式", "当前状态", "交易单号", "商户单号", "备注"])
    ws.append([datetime(2026, 5, 24, 12, 31), "商户消费", "示例午餐店", "示例午餐", "支出", 25.5, "零钱", "支付成功", "wx001", "mch001", "/"])
    wb.save(path)

    assert detect_source(path) is SourceType.WECHAT
    records = parse_bill_file(path)

    assert len(records) == 1
    assert records[0].source is SourceType.WECHAT
    assert records[0].transaction_time == datetime(2026, 5, 24, 12, 31)
    assert records[0].amount == Decimal("25.50")
    assert records[0].account_name == "零钱"
    assert records[0].description == "示例午餐"


def test_reads_qianji_import_template_headers_without_example_rows() -> None:
    template = read_qianji_import_template(SAMPLES / "qianji_import_template.csv")

    assert template.headers == ["时间", "分类", "二级分类", "类型", "金额", "账户1", "账户2", "备注", "账单标记", "手续费", "优惠券", "标签", "账单图片"]


def test_matching_uses_sanitized_records_not_real_file_dates() -> None:
    qianji = parse_bill_file(SAMPLES / "qianji_export.csv")
    external = parse_bill_file(SAMPLES / "alipay.csv")

    matches = reconcile_transactions(qianji, external)

    assert matches[0].level is MatchLevel.STRONG
    assert matches[1].level is MatchLevel.UNMATCHED
    missing = find_missing_transactions(qianji, external)
    assert [item.transaction.amount for item in missing] == [Decimal("36.80")]


def test_exports_missing_transactions_using_qianji_v10_template_order() -> None:
    qianji = parse_bill_file(SAMPLES / "qianji_export.csv")
    external = parse_bill_file(SAMPLES / "alipay.csv")
    missing = find_missing_transactions(qianji, external)

    csv_text = export_qianji_import_csv(SAMPLES / "qianji_import_template.csv", missing)

    lines = csv_text.splitlines()
    assert lines[0] == "时间,分类,二级分类,类型,金额,账户1,账户2,备注,账单标记,手续费,优惠券,标签,账单图片"
    assert lines[1] == "2026/5/26 08:30,待分类,,支出,36.80,招商银行储蓄卡,,示例早餐店 示例早餐 来源:alipay,,,,,"
