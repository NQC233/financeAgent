"""MessageFormatter 单元测试。"""

from __future__ import annotations

import pytest

from astrbot_plugin.message_formatter import (
    MessageFormatter,
    ROLE_NAMES,
    _role_label,
    _sorted_role_labels,
)


class TestRoleLabels:
    """角色名映射测试。"""

    def test_known_roles(self) -> None:
        """已知角色有正确的中文名。"""
        assert _role_label("qianji_export") == "钱迹导出"
        assert _role_label("wechat") == "微信"
        assert _role_label("alipay") == "支付宝"
        assert _role_label("qianji_import_template") == "钱迹导入模板"

    def test_unknown_role_fallback(self) -> None:
        """未知角色返回原文。"""
        assert _role_label("unknown_role") == "unknown_role"

    def test_sorted_role_labels(self) -> None:
        """角色标签排序正确。"""
        roles = {"wechat", "alipay", "qianji_export"}
        labels = _sorted_role_labels(roles)
        assert labels == ["支付宝", "钱迹导出", "微信"]  # 按英文 key 排序: alipay < qianji_export < wechat


class TestHelp:
    """帮助信息测试。"""

    def test_help_contains_all_commands(self, fmt: MessageFormatter) -> None:
        """帮助文本包含所有命令。"""
        text = fmt.help_text()
        assert "/对账 开始" in text
        assert "/对账 状态" in text
        assert "/对账 余额" in text
        assert "/对账 执行" in text
        assert "/对账 取消" in text
        assert "/帮助" in text

    def test_help_contains_file_upload_info(self, fmt: MessageFormatter) -> None:
        """帮助文本包含文件上传说明。"""
        text = fmt.help_text()
        assert "直接发送文件" in text
        assert "钱迹导出" in text or "钱迹" in text
        assert "微信" in text
        assert "支付宝" in text

    def test_help_contains_balance_format(self, fmt: MessageFormatter) -> None:
        """帮助文本包含余额格式说明。"""
        text = fmt.help_text()
        assert "本月实际余额" in text
        assert "总资产" in text

    def test_help_returns_string(self, fmt: MessageFormatter) -> None:
        """帮助文本是字符串。"""
        assert isinstance(fmt.help_text(), str)


class TestTaskMessages:
    """任务相关消息测试。"""

    def test_task_created_contains_ids(self, fmt: MessageFormatter) -> None:
        """任务创建消息包含 task_id 和 month。"""
        text = fmt.task_created("tsk_20260606_abc123", "2026-05")
        assert "tsk_20260606_abc123" in text
        assert "2026-05" in text

    def test_task_created_prompts_upload(self, fmt: MessageFormatter) -> None:
        """提示上传文件。"""
        text = fmt.task_created("tsk_001", "2026-05")
        assert "上传" in text or "账单" in text

    def test_task_status_shows_info(self, fmt: MessageFormatter) -> None:
        """任务状态包含关键信息。"""
        from astrbot_plugin.session_manager import UserSession
        s = UserSession(
            user_id="test",
            task_id="tsk_001",
            month="2026-05",
            status="files_uploaded",
        )
        s.uploaded_roles = {"qianji_export", "wechat"}
        s.balance_submitted = True

        text = fmt.task_status(s)
        assert "tsk_001" in text
        assert "2026-05" in text
        assert "已上传" in text
        assert "已提交" in text

    def test_task_cancelled_contains_id(self, fmt: MessageFormatter) -> None:
        """取消消息包含 task_id。"""
        text = fmt.task_cancelled("tsk_001")
        assert "tsk_001" in text

    def test_no_active_task(self, fmt: MessageFormatter) -> None:
        """无活跃任务提示。"""
        text = fmt.no_active_task()
        assert "/对账 开始" in text


class TestFileMessages:
    """文件消息测试。"""

    def test_file_uploaded_with_missing(self, fmt: MessageFormatter) -> None:
        """文件上传成功但还有缺失。"""
        text = fmt.file_uploaded(
            "qianji_export", "test.csv", 50, {"wechat", "alipay"},
        )
        assert "钱迹导出" in text
        assert "50" in text
        assert "还需上传" in text

    def test_file_uploaded_all_complete(self, fmt: MessageFormatter) -> None:
        """所有文件齐备的消息。"""
        text = fmt.file_uploaded(
            "wechat", "wechat.xlsx", 30, set(),
        )
        assert "微信" in text
        assert "30" in text
        assert "所有文件已齐备" in text
        assert "/对账 执行" in text

    def test_duplicate_file(self, fmt: MessageFormatter) -> None:
        """重复文件消息。"""
        text = fmt.duplicate_file()
        assert "已上传" in text
        assert "/对账 取消" in text

    def test_unrecognized_file_type(self, fmt: MessageFormatter) -> None:
        """无法识别文件类型消息。"""
        text = fmt.unrecognized_file_type()
        assert "无法识别" in text

    def test_file_download_failed(self, fmt: MessageFormatter) -> None:
        """文件下载失败消息。"""
        text = fmt.file_download_failed()
        assert "获取失败" in text


class TestBalanceMessages:
    """余额消息测试。"""

    def test_awaiting_balance_text(self, fmt: MessageFormatter) -> None:
        """提示输入余额文本。"""
        text = fmt.awaiting_balance_text()
        assert "余额" in text
        assert "总资产" in text

    def test_balance_submitted(self, fmt: MessageFormatter) -> None:
        """余额提交成功包含数量。"""
        text = fmt.balance_submitted(3, 2)
        assert "3" in text
        assert "资产账户" in text
        assert "2" in text
        assert "负债账户" in text

    def test_balance_parse_failed(self, fmt: MessageFormatter) -> None:
        """余额解析失败消息。"""
        text = fmt.balance_parse_failed()
        assert "解析失败" in text
        assert "格式" in text


class TestReconcileMessages:
    """对账消息测试。"""

    def test_missing_files(self, fmt: MessageFormatter) -> None:
        """缺少文件消息。"""
        text = fmt.missing_files({"wechat", "alipay"})
        assert "缺少" in text
        assert "微信" in text
        assert "支付宝" in text

    def test_reconcile_summary_basic(self, fmt: MessageFormatter) -> None:
        """对账摘要包含所有必要字段。"""
        summary = {
            "month": "2026-05",
            "qianji_filtered": 100,
            "wechat_filtered": 80,
            "alipay_filtered": 50,
            "match_strong": 60,
            "match_medium": 15,
            "match_weak": 5,
            "match_unmatched": 20,
            "missing_count": 15,
            "missing_total": 1234.56,
            "processing_time_seconds": 2.5,
        }
        text = fmt.reconcile_summary(summary)
        assert "2026-05" in text
        assert "100" in text
        assert "80" in text
        assert "50" in text
        assert "60" in text  # strong
        assert "15" in text  # medium
        assert "5" in text   # weak
        assert "20" in text  # unmatched
        assert "15" in text  # missing count
        assert "1,234.56" in text
        assert "2.5" in text  # processing time
        assert "漏记导入 CSV" in text or "月度报告" in text

    def test_reconcile_summary_with_balance(self, fmt: MessageFormatter) -> None:
        """对账摘要包含余额核对信息。"""
        summary = {
            "month": "2026-05",
            "qianji_filtered": 10,
            "wechat_filtered": 5,
            "alipay_filtered": 3,
            "match_strong": 3,
            "match_medium": 2,
            "match_weak": 1,
            "match_unmatched": 2,
            "missing_count": 1,
            "missing_total": 100.00,
            "processing_time_seconds": 1.0,
            "balance_check": {
                "status": "✓ 核对通过",
                "total_assets": 50000.00,
                "ledger_estimate": 49800.00,
                "difference": 200.00,
            },
        }
        text = fmt.reconcile_summary(summary)
        assert "余额核对" in text
        assert "核对通过" in text

    def test_reconcile_failed(self, fmt: MessageFormatter) -> None:
        """对账失败消息。"""
        text = fmt.reconcile_failed()
        assert "失败" in text

    def test_cannot_reconcile(self, fmt: MessageFormatter) -> None:
        """不允许对账消息。"""
        from astrbot_plugin.session_manager import UserSession
        s = UserSession(
            user_id="test", task_id="tsk_001", month="2026-05", status="created",
        )
        text = fmt.cannot_reconcile(s)
        assert "不允许" in text or "缺少" in text

    def test_cannot_submit_balance(self, fmt: MessageFormatter) -> None:
        """不允许提交余额消息。"""
        from astrbot_plugin.session_manager import UserSession
        s = UserSession(
            user_id="test", task_id="tsk_001", month="2026-05", status="created",
        )
        text = fmt.cannot_submit_balance(s)
        assert "不允许" in text

    def test_cannot_upload_file(self, fmt: MessageFormatter) -> None:
        """不允许上传文件消息。"""
        from astrbot_plugin.session_manager import UserSession
        s = UserSession(
            user_id="test", task_id="tsk_001", month="2026-05", status="completed",
        )
        text = fmt.cannot_upload_file(s)
        assert "不允许" in text


class TestErrorMessages:
    """错误消息测试。"""

    def test_api_error_404(self, fmt: MessageFormatter) -> None:
        """404 → 任务不存在消息。"""
        text = fmt.api_error(status_code=404)
        assert "不存在" in text or "过期" in text

    def test_api_error_409(self, fmt: MessageFormatter) -> None:
        """409 → 重复/冲突消息。"""
        text = fmt.api_error(status_code=409)
        assert "已上传" in text

    def test_api_error_415(self, fmt: MessageFormatter) -> None:
        """415 → 无法识别文件。"""
        text = fmt.api_error(status_code=415)
        assert "无法识别" in text

    def test_api_error_500(self, fmt: MessageFormatter) -> None:
        """500 → 对账失败但不泄露详情。"""
        text = fmt.api_error(status_code=500, detail="内部错误: /tmp/xxx 文件损坏")
        assert "/tmp/" not in text
        assert "损坏" not in text

    def test_api_error_no_status(self, fmt: MessageFormatter) -> None:
        """无状态码 → 服务不可用。"""
        text = fmt.api_error(status_code=None)
        assert "不可用" in text or "失败" in text

    def test_api_error_no_path_leak(self, fmt: MessageFormatter) -> None:
        """错误消息不泄露文件路径。"""
        text = fmt.api_error(
            status_code=500,
            detail="处理 /tmp/finance_core_uploads/tsk_xxx/wechat.xlsx 时出错",
        )
        assert "/tmp/finance_core_uploads" not in text

    def test_api_error_no_connection_string_leak(self, fmt: MessageFormatter) -> None:
        """错误消息不泄露连接串。"""
        text = fmt.api_error(
            status_code=500,
            detail="postgresql+asyncpg://user:pass@localhost/db 连接失败",
        )
        assert "postgresql" not in text


class TestResultFiles:
    """结果文件消息测试。"""

    def test_result_file_missing(self, fmt: MessageFormatter) -> None:
        """结果文件缺失消息。"""
        text = fmt.result_file_missing("missing_csv")
        assert "漏记" in text

    def test_result_file_name(self, fmt: MessageFormatter) -> None:
        """结果文件名包含月份信息。"""
        name = fmt.result_file_name("missing_csv", "tsk_20260501_abc123")
        assert "202605" in name
        assert ".csv" in name

        name = fmt.result_file_name("report_md", "tsk_20260601_def456")
        assert "202606" in name
        assert ".md" in name


class TestServiceMessages:
    """服务状态消息测试。"""

    def test_service_unavailable(self, fmt: MessageFormatter) -> None:
        """服务不可用消息。"""
        text = fmt.service_unavailable()
        assert "不可用" in text or "稍后重试" in text


class TestSanitization:
    """脱敏验证。"""

    def test_summary_no_sensitive_fields(self, fmt: MessageFormatter) -> None:
        """对账摘要不包含敏感字段。"""
        summary = {
            "month": "2026-05",
            "qianji_filtered": 100,
            "wechat_filtered": 80,
            "alipay_filtered": 50,
            "match_strong": 60,
            "match_medium": 15,
            "match_weak": 5,
            "match_unmatched": 20,
            "missing_count": 15,
            "missing_total": 1234.56,
            "processing_time_seconds": 2.5,
        }
        text = fmt.reconcile_summary(summary)
        # 不包含可能泄露的字段名
        assert "counterparty" not in text.lower()
        assert "account_name" not in text.lower()
        assert "order" not in text.lower()

    def test_all_formatters_return_strings(self, fmt: MessageFormatter) -> None:
        """所有 formatter 方法返回字符串。"""
        methods = [
            ("help_text", []),
            ("task_created", ["tsk_001", "2026-05"]),
            ("task_cancelled", ["tsk_001"]),
            ("no_active_task", []),
            ("service_unavailable", []),
            ("awaiting_balance_text", []),
            ("balance_parse_failed", []),
            ("duplicate_file", []),
            ("unrecognized_file_type", []),
            ("file_download_failed", []),
            ("reconcile_failed", []),
        ]

        for method_name, args in methods:
            result = getattr(fmt, method_name)(*args)
            assert isinstance(result, str), (
                f"{method_name}() 应返回 str，实际返回 {type(result)}"
            )
