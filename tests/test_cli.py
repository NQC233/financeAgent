from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook

from finance_core import (
    Direction,
    MatchLevel,
    SourceType,
    build_markdown_report,
    build_summary_json,
    detect_source,
    filter_transactions_by_month,
    find_missing_transactions,
    parse_bill_file,
    parse_month,
    reconcile_transactions,
)
from finance_core.cli import run_reconcile_cli
from finance_core.models import MissingTransaction, TransactionRecord

SAMPLES = Path(__file__).resolve().parents[1] / "samples" / "sanitized"


# ═══════════════════════════════════════════════════════════════════════
# 月份解析单元测试
# ═══════════════════════════════════════════════════════════════════════


class TestParseMonth:
    def test_accepts_valid_yyyy_mm(self) -> None:
        start, end = parse_month("2026-05")
        assert start == datetime(2026, 5, 1)
        assert end == datetime(2026, 6, 1)

    def test_december_rollover(self) -> None:
        start, end = parse_month("2026-12")
        assert start == datetime(2026, 12, 1)
        assert end == datetime(2027, 1, 1)

    def test_january(self) -> None:
        start, end = parse_month("2026-01")
        assert start == datetime(2026, 1, 1)
        assert end == datetime(2026, 2, 1)

    @pytest.mark.parametrize(
        "bad_input",
        [
            "2026/05",
            "2026-5",
            "",
            "abc",
            "2026-13",
            "2026-00",
            "20261-05",
        ],
    )
    def test_rejects_bad_formats(self, bad_input: str) -> None:
        with pytest.raises(ValueError, match="月份格式错误"):
            parse_month(bad_input)

    def test_rejects_none(self) -> None:
        with pytest.raises(ValueError):
            parse_month(None)  # type: ignore[arg-type]


# ═══════════════════════════════════════════════════════════════════════
# 月份过滤测试
# ═══════════════════════════════════════════════════════════════════════


class TestFilterTransactionsByMonth:
    def test_keeps_in_month_records_only(self) -> None:
        records = [
            _make_record("2026-05-01 00:00:00"),
            _make_record("2026-05-15 12:00:00"),
            _make_record("2026-05-31 23:59:59"),
            _make_record("2026-04-30 23:59:59"),
            _make_record("2026-06-01 00:00:00"),
        ]
        filtered = filter_transactions_by_month(records, "2026-05")
        assert len(filtered) == 3

    def test_empty_list(self) -> None:
        assert filter_transactions_by_month([], "2026-05") == []

    def test_boundary_midnight(self) -> None:
        records = [
            _make_record("2026-05-01 00:00:00"),  # 应该保留
            _make_record("2026-06-01 00:00:00"),  # 不应该保留
        ]
        filtered = filter_transactions_by_month(records, "2026-05")
        assert len(filtered) == 1


# ═══════════════════════════════════════════════════════════════════════
# 报告生成测试
# ═══════════════════════════════════════════════════════════════════════


class TestBuildMarkdownReport:
    def test_has_all_required_sections(self) -> None:
        report = build_markdown_report(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            input_files=[{"role": "钱迹导出账单", "filename": "qianji.csv", "detected": "钱迹导出账单", "status": "✓"}],
            qianji_total=10,
            qianji_filtered=5,
            wechat_total=3,
            wechat_filtered=3,
            alipay_total=4,
            alipay_filtered=4,
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={"strong": 1, "medium": 0, "unmatched": 1},
            missing_transactions=[],
            special_transactions=[],
            output_files={
                "疑似漏记导入文件": "missing-qianji-import-2026-05.csv",
                "月度对账报告": "reconcile-report-2026-05.md",
                "机器可读摘要": "summary-2026-05.json",
            },
        )
        assert "# 2026-05 月度财务报告" in report
        assert "## 月度总览" in report
        assert "## 余额核对" in report
        assert "## 负债摘要" in report
        assert "## 收入支出" in report
        assert "## 消费结构" in report
        assert "## 异常提醒" in report
        assert "## 疑似漏记流水" in report
        assert "## 对账明细" in report
        assert "## 已知限制" in report

    def test_includes_stats_numbers(self) -> None:
        report = build_markdown_report(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            input_files=[{"role": "钱迹导出账单", "filename": "q.csv", "detected": "钱迹导出账单", "status": "✓"}],
            qianji_total=10,
            qianji_filtered=5,
            wechat_total=3,
            wechat_filtered=3,
            alipay_total=4,
            alipay_filtered=4,
            qianji_stats={"expense_count": 3, "expense_total": Decimal("100.00"), "income_count": 2, "income_total": Decimal("50.00"), "total": 10, "filtered": 5},
            wechat_stats={"expense_count": 2, "expense_total": Decimal("60.00"), "income_count": 1, "income_total": Decimal("10.00"), "total": 3, "filtered": 3},
            alipay_stats={"expense_count": 3, "expense_total": Decimal("80.00"), "income_count": 1, "income_total": Decimal("20.00"), "total": 4, "filtered": 4},
            match_stats={"strong": 2, "medium": 1, "unmatched": 3},
            missing_transactions=[],
            special_transactions=[],
            output_files={"x": "y.csv"},
        )
        assert "强匹配 | 2" in report
        assert "中匹配 | 1" in report
        assert "未匹配 | 3" in report
        assert "100.00" in report

    def test_shows_missing_table(self) -> None:
        t = _make_record("2026-05-26 08:30:00", amount=Decimal("36.80"))
        missing = [
            MissingTransaction(
                transaction=t,
                suggested_qianji_category="待分类",
                suggested_qianji_subcategory="",
                suggested_account="招商银行储蓄卡",
                suggested_note="示例早餐店 示例早餐 来源:alipay",
            )
        ]
        report = build_markdown_report(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            input_files=[{"role": "钱迹导出账单", "filename": "q.csv", "detected": "钱迹导出账单", "status": "✓"}],
            qianji_total=1, qianji_filtered=1,
            wechat_total=0, wechat_filtered=0,
            alipay_total=1, alipay_filtered=1,
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={"strong": 0, "medium": 0, "unmatched": 1},
            missing_transactions=missing,
            special_transactions=[],
            output_files={"x": "y.csv"},
        )
        assert "36.80" in report
        assert "待分类" in report

    def test_shows_special_overview(self) -> None:
        special = [
            _make_record("2026-05-25 09:00:00", special_type="退款"),
            _make_record("2026-05-24 12:00:00", special_type="红包"),
        ]
        report = build_markdown_report(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            input_files=[{"role": "钱迹导出账单", "filename": "q.csv", "detected": "钱迹导出账单", "status": "✓"}],
            qianji_total=2, qianji_filtered=2,
            wechat_total=0, wechat_filtered=0,
            alipay_total=0, alipay_filtered=0,
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={"strong": 0, "medium": 0, "unmatched": 0},
            missing_transactions=[],
            special_transactions=special,
            output_files={"x": "y.csv"},
        )
        assert "退款" in report
        assert "红包" in report

    def test_empty_missing_and_special(self) -> None:
        report = build_markdown_report(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            input_files=[{"role": "钱迹导出账单", "filename": "q.csv", "detected": "钱迹导出账单", "status": "✓"}],
            qianji_total=0, qianji_filtered=0,
            wechat_total=0, wechat_filtered=0,
            alipay_total=0, alipay_filtered=0,
            qianji_stats=_empty_stats(),
            wechat_stats=_empty_stats(),
            alipay_stats=_empty_stats(),
            match_stats={"strong": 0, "medium": 0, "unmatched": 0},
            missing_transactions=[],
            special_transactions=[],
            output_files={"x": "y.csv"},
        )
        assert "无疑似漏记流水" in report
        assert "无特殊流水" in report


# ═══════════════════════════════════════════════════════════════════════
# JSON 摘要测试
# ═══════════════════════════════════════════════════════════════════════


class TestBuildSummaryJson:
    def test_no_sensitive_fields(self) -> None:
        summary = build_summary_json(
            month="2026-05",
            processed_at=datetime(2026, 5, 30, 12, 0, 0),
            status="success",
            qianji_stats={"total": 10, "filtered": 5, "expense_count": 3, "expense_total": Decimal("100"), "income_count": 2, "income_total": Decimal("50")},
            wechat_stats={"total": 3, "filtered": 3, "expense_count": 1, "expense_total": Decimal("30"), "income_count": 0, "income_total": Decimal("0")},
            alipay_stats={"total": 4, "filtered": 4, "expense_count": 2, "expense_total": Decimal("40"), "income_count": 1, "income_total": Decimal("20")},
            match_stats={"strong": 1, "medium": 0, "unmatched": 1},
            missing_count=1,
            missing_total="36.80",
            special_count=1,
            output_files={"missing_csv": "missing.csv"},
        )
        json_str = json.dumps(summary, ensure_ascii=False)
        # 敏感字段不应出现
        assert "counterparty" not in json_str.lower()
        assert "备注" not in json_str
        assert "account_name" not in json_str
        # 应有字段
        assert summary["month"] == "2026-05"
        assert summary["status"] == "success"
        assert summary["match_stats"]["strong"] == 1
        assert summary["missing"]["count"] == 1
        assert summary["missing"]["total_amount"] == "36.80"


# ═══════════════════════════════════════════════════════════════════════
# CLI 退出码测试
# ═══════════════════════════════════════════════════════════════════════


class TestCliExitCodes:
    def test_missing_month_returns_2(self) -> None:
        rc = run_reconcile_cli(["reconcile"])
        assert rc == 2

    def test_bad_month_format_returns_2(self) -> None:
        rc = run_reconcile_cli([
            "reconcile", "--month", "2026/05",
            "--qianji-export", "x", "--wechat-bill", "x",
            "--alipay-bill", "x", "--qianji-template", "x",
            "--output-dir", "x",
        ])
        assert rc == 2

    def test_nonexistent_file_returns_2(self, tmp_path: Path) -> None:
        rc = run_reconcile_cli([
            "reconcile", "--month", "2026-05",
            "--qianji-export", str(tmp_path / "nonexistent.csv"),
            "--wechat-bill", str(tmp_path / "nonexistent.xlsx"),
            "--alipay-bill", str(tmp_path / "nonexistent.csv"),
            "--qianji-template", str(tmp_path / "nonexistent.csv"),
            "--output-dir", str(tmp_path / "out"),
        ])
        assert rc == 2

    def test_unwritable_output_dir_returns_2(self, tmp_path: Path) -> None:
        # 创建只读目录
        ro = tmp_path / "readonly"
        ro.mkdir()
        ro.chmod(0o444)
        # 创建能通过 detect_source 校验的 dummy 文件
        qianji_dummy = tmp_path / "qianji_dummy.csv"
        qianji_dummy.write_text(
            "ID,时间,分类,二级分类,类型,金额,币种,账户1,账户2,备注\n",
            encoding="utf-8-sig",
        )
        alipay_dummy = tmp_path / "alipay_dummy.csv"
        alipay_dummy.write_text(
            "交易时间,交易分类,交易对方,商品说明,收/支,金额,收/付款方式,交易状态\n",
            encoding="gb18030",
        )
        template_dummy = tmp_path / "template_dummy.csv"
        template_dummy.write_text(
            "时间,分类,二级分类,类型,金额,账户1,账户2,备注,账单标记\n",
            encoding="utf-8-sig",
        )
        dummy_wechat = _make_minimal_wechat_xlsx(tmp_path / "dummy.xlsx")

        rc = run_reconcile_cli([
            "reconcile", "--month", "2026-05",
            "--qianji-export", str(qianji_dummy),
            "--wechat-bill", str(dummy_wechat),
            "--alipay-bill", str(alipay_dummy),
            "--qianji-template", str(template_dummy),
            "--output-dir", str(ro / "subdir"),
        ])

        ro.chmod(0o755)  # 恢复以便清理
        # 目录创建失败 → 返回 2
        assert rc in (2, 4)


# ═══════════════════════════════════════════════════════════════════════
# 端到端集成测试 (使用 sanitized/ 样例)
# ═══════════════════════════════════════════════════════════════════════


class TestEndToEndCli:
    """End-to-end test using only sanitized samples and temp-generated wechat XLSX."""

    def test_full_reconcile_pipeline(self, tmp_path: Path) -> None:
        # 准备微信 XLSX 测试数据
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
        _make_minimal_wechat_xlsx(wechat_path)

        output_dir = tmp_path / "out"
        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(wechat_path),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--output-dir", str(output_dir),
        ])
        assert rc == 0

        # 检查输出文件存在
        missing_csv = output_dir / "missing-qianji-import-2026-05.csv"
        report_md = output_dir / "reconcile-report-2026-05.md"
        summary_json = output_dir / "summary-2026-05.json"
        assert missing_csv.exists()
        assert report_md.exists()
        assert summary_json.exists()

        # 检查 CSV 表头等于钱迹导入模板 V10 字段顺序
        csv_lines = missing_csv.read_text(encoding="utf-8-sig").splitlines()
        assert csv_lines[0] == "时间,分类,二级分类,类型,金额,账户1,账户2,备注,账单标记,手续费,优惠券,标签,账单图片"

        # 疑似漏记只应包含支出，不包含特殊类型
        for line in csv_lines[1:]:
            fields = line.split(",")
            # 类型字段 (index 3) 必须是 "支出"
            assert fields[3] == "支出"

        # 检查报告中包含核心统计
        report = report_md.read_text(encoding="utf-8")
        assert "# 2026-05 月度财务报告" in report
        assert "## 月度总览" in report
        assert "## 对账明细" in report
        assert "## 疑似漏记流水" in report
        assert "## 特殊流水概览" in report
        # 输入文件识别结果
        assert "| 角色 | 文件名 | 识别来源 | 状态 |" in report
        assert "钱迹导出账单" in report
        assert "微信账单" in report
        assert "支付宝账单" in report
        assert "钱迹导入模板" in report

        # 检查 JSON 摘要不含敏感字段
        summary = json.loads(summary_json.read_text(encoding="utf-8"))
        assert summary["month"] == "2026-05"
        assert summary["status"] == "success"
        summary_str = json.dumps(summary, ensure_ascii=False)
        assert "counterparty" not in summary_str.lower()
        assert "备注" not in summary_str

        # 验证终端输出不包含完整商户名
        # (终端输出在 CLI 中打印到 stdout，此处通过函数调用测试，不可直接捕获；
        #  隐私检查通过 JSON 和 Markdown 的内容做静态验证。)

    def test_csv_only_contains_unmatched_expenses(self, tmp_path: Path) -> None:
        """验证疑似漏记 CSV 只包含未匹配的普通支出，不含退款/转账/红包/提现/群收款."""
        wechat_path = tmp_path / "wechat-2026-05.xlsx"
        _make_minimal_wechat_xlsx(wechat_path)

        output_dir = tmp_path / "out"
        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(wechat_path),
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--output-dir", str(output_dir),
        ])
        assert rc == 0

        csv_content = (output_dir / "missing-qianji-import-2026-05.csv").read_text(
            encoding="utf-8-sig"
        )
        for keyword in ("退款", "转账", "红包", "提现", "群收款"):
            assert keyword not in csv_content, f"疑似漏记 CSV 不应包含特殊类型：{keyword}"

    def test_swapped_qianji_alipay_returns_3(self, tmp_path: Path) -> None:
        """钱迹导出参数传入支付宝文件 → 退出码 3."""
        wechat_path = tmp_path / "wechat.xlsx"
        _make_minimal_wechat_xlsx(wechat_path)
        output_dir = tmp_path / "out"

        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "alipay.csv"),  # 错位：支付宝文件
            "--wechat-bill", str(wechat_path),
            "--alipay-bill", str(SAMPLES / "qianji_export.csv"),  # 错位：钱迹文件
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--output-dir", str(output_dir),
        ])
        assert rc == 3

    def test_swapped_wechat_qianji_returns_3(self, tmp_path: Path) -> None:
        """微信参数传入钱迹 CSV → 退出码 3."""
        output_dir = tmp_path / "out"

        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(SAMPLES / "qianji_export.csv"),
            "--wechat-bill", str(SAMPLES / "qianji_export.csv"),  # 错位：钱迹 CSV 不是 XLSX
            "--alipay-bill", str(SAMPLES / "alipay.csv"),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--output-dir", str(output_dir),
        ])
        assert rc == 3

    def test_exit_code_3_for_bad_file(self, tmp_path: Path) -> None:
        """不可识别的文件返回退出码 3."""
        bad_csv = tmp_path / "bad.csv"
        bad_csv.write_text("col1,col2\n1,2\n", encoding="utf-8")
        bad_xlsx = tmp_path / "bad.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.append(["A", "B"])
        wb.save(bad_xlsx)

        output_dir = tmp_path / "out"
        rc = run_reconcile_cli([
            "reconcile",
            "--month", "2026-05",
            "--qianji-export", str(bad_csv),  # 不可识别
            "--wechat-bill", str(bad_xlsx),  # 不可识别
            "--alipay-bill", str(bad_csv),
            "--qianji-template", str(SAMPLES / "qianji_import_template.csv"),
            "--output-dir", str(output_dir),
        ])
        assert rc == 3


# ═══════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════


def _make_record(
    time_str: str,
    amount: Decimal | None = None,
    special_type: str = "普通消费",
    source: SourceType | None = None,
) -> TransactionRecord:
    return TransactionRecord(
        source=source or SourceType.ALIPAY,
        transaction_time=datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S"),
        amount=amount or Decimal("10.00"),
        direction=Direction.EXPENSE,
        account_name="test_account",
        counterparty="test_merchant",
        category="test_category",
        subcategory="",
        description="test_description",
        raw_data={},
        special_type=special_type,
    )


def _empty_stats() -> dict:
    return {
        "total": 0,
        "filtered": 0,
        "expense_count": 0,
        "expense_total": Decimal("0.00"),
        "income_count": 0,
        "income_total": Decimal("0.00"),
    }


def _make_minimal_wechat_xlsx(path: Path) -> Path:
    """Create a minimal wechat XLSX with header at row 18 (matching real format)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["微信支付账单明细"])
    for _ in range(16):
        ws.append([])
    ws.append([
        "交易时间", "交易类型", "交易对方", "商品", "收/支",
        "金额(元)", "支付方式", "当前状态", "交易单号", "商户单号", "备注",
    ])
    # 一笔普通支出 — 会成为疑似漏记
    ws.append([
        datetime(2026, 5, 24, 12, 31), "商户消费", "商户A", "商品A",
        "支出", 50.0, "零钱", "支付成功", "wx001", "mch001", "/",
    ])
    # 一笔红包 — 特殊类型，不进入疑似漏记
    ws.append([
        datetime(2026, 5, 25, 10, 0), "微信红包", "好友B", "红包",
        "收入", 5.0, "零钱", "支付成功", "wx002", "mch002", "/",
    ])
    wb.save(path)
    return path
