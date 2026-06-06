"""插件集成测试。

Mock AstrMessageEvent 和 FinanceCoreClient，验证插件命令和事件处理逻辑。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from astrbot_plugin.main import (
    FinanceReconcilePlugin,
    _last_month,
    _infer_month_from_filename,
    _validate_month,
    _looks_like_balance_text,
    _extract_balance_after_command,
)
from astrbot_plugin.finance_core_client import FinanceCoreError


# ── 工具函数测试 ────────────────────────────────────────────────────────


class TestMonthUtils:
    """月份工具函数。"""

    def test_validate_valid_month(self) -> None:
        assert _validate_month("2026-05") == "2026-05"

    def test_validate_invalid_month(self) -> None:
        assert _validate_month("invalid") is None
        assert _validate_month("2026-5") is None
        assert _validate_month("202605") is None

    def test_infer_month_from_filename(self) -> None:
        assert _infer_month_from_filename("微信支付账单(2026-05).xlsx") == "2026-05"
        assert _infer_month_from_filename("alipay_2026-06.csv") == "2026-06"
        assert _infer_month_from_filename("no_month.csv") is None
        assert _infer_month_from_filename("2026-13") is None  # 无效月份

    def test_last_month_normal(self) -> None:
        """_last_month 返回 YYYY-MM 格式。"""
        result = _last_month()
        assert len(result) == 7
        assert result[4] == "-"
        assert 1 <= int(result[5:7]) <= 12


class TestBalanceDetection:
    """余额文本检测。"""

    def test_looks_like_balance_with_total_assets(self) -> None:
        assert _looks_like_balance_text("总资产：10000.00") is True

    def test_looks_like_balance_with_keyword(self) -> None:
        assert _looks_like_balance_text("本月实际余额：") is True

    def test_does_not_look_like_balance(self) -> None:
        assert _looks_like_balance_text("hello world") is False
        assert _looks_like_balance_text("") is False

    def test_extract_balance_after_command(self) -> None:
        """命令前缀 + 余额文本（完整消息）。"""
        text = "/对账 余额\n本月实际余额：\n总资产：10000.00\n微信余额：500.00"
        result = _extract_balance_after_command(text)
        assert result is not None
        assert "总资产" in result
        assert "/对账" not in result  # 前缀已被剥离

    def test_extract_balance_without_prefix(self) -> None:
        """仅余额文本（AstrBot 已剥离命令前缀）。"""
        text = "本月实际余额：\n总资产：10000.00\n微信余额：500.00"
        result = _extract_balance_after_command(text)
        assert result is not None
        assert "总资产" in result

    def test_extract_no_balance_text(self) -> None:
        assert _extract_balance_after_command("just some text") is None

    def test_extract_empty_text(self) -> None:
        assert _extract_balance_after_command("") is None


# ── Mock Event ────────────────────────────────────────────────────────────


@dataclass
class MockFileComponent:
    """模拟 AstrBot File 消息组件。"""
    file: str | None = None
    url: str | None = None
    name: str = "test_file.csv"


class MockMessageObj:
    """模拟 AstrBotMessage 对象。"""
    def __init__(self, message_chain: list[Any] | None = None, message_str: str = ""):
        self.message = message_chain or []
        self.message_str = message_str


@dataclass
class CollectedResult:
    """收集 yield 的结果。"""
    type: str  # "text" | "chain"
    text: str = ""
    chain: list[Any] = field(default_factory=list)


class MockEvent:
    """模拟 AstrMessageEvent。

    用法:
        event = MockEvent(user_id="user123", message_str="/对账 开始 2026-05")
        async for result in plugin.reconcile_start(event):
            collected.append(result)
    """

    def __init__(
        self,
        user_id: str = "test_user_123",
        message_str: str = "",
        message_chain: list[Any] | None = None,
    ):
        self._user_id = user_id
        self.message_str = message_str
        self._message_chain = message_chain or []
        self.results: list[CollectedResult] = []

    def get_sender_id(self) -> str:
        return self._user_id

    def get_sender_name(self) -> str:
        return "Test User"

    @property
    def message_obj(self) -> MockMessageObj:
        return MockMessageObj(self._message_chain, self.message_str)

    def plain_result(self, text: str) -> CollectedResult:
        """返回一个可被 yield 收集的结果对象。"""
        r = CollectedResult(type="text", text=text)
        self.results.append(r)
        return r

    def chain_result(self, chain: list[Any]) -> CollectedResult:
        """返回一个可被 yield 收集的结果对象。"""
        r = CollectedResult(type="chain", chain=chain)
        self.results.append(r)
        return r


# ── 辅助函数 ─────────────────────────────────────────────────────────────


async def _collect(gen: AsyncGenerator) -> list[CollectedResult]:
    """收集异步生成器的所有 yield 结果。"""
    results = []
    async for item in gen:
        results.append(item)
    return results


def _make_plugin(
    config: dict[str, Any] | None = None,
    client_mock: Any = None,
) -> FinanceReconcilePlugin:
    """创建测试用插件实例。

    Args:
        config: 插件配置
        client_mock: FinanceCoreClient mock（可选）
    """
    if config is None:
        config = {"finance_core_url": "http://test:8900", "finance_core_timeout": 30}

    context = MagicMock()
    plugin = FinanceReconcilePlugin(context, config)

    if client_mock is not None:
        plugin.client = client_mock

    return plugin


def _setup_client_mock(**overrides: Any) -> AsyncMock:
    """创建 FinanceCoreClient 的 AsyncMock，设置通用默认值。

    常用 overrides:
        health_check=AsyncMock(return_value=True)
        create_task=AsyncMock(return_value={...})
        trigger_reconcile=AsyncMock(return_value={...})
    """
    mock = AsyncMock()

    # 默认返回值
    mock.health_check = AsyncMock(return_value=True)
    mock.create_task = AsyncMock(return_value={
        "task_id": "tsk_20260606_test",
        "user_id": "default",
        "month": "2026-05",
        "status": "created",
        "created_at": "2026-06-06T10:00:00Z",
        "updated_at": "2026-06-06T10:00:00Z",
        "completed_at": None,
        "error_message": None,
    })
    mock.upload_file = AsyncMock(return_value={
        "file_id": "f_test001",
        "role": "qianji_export",
        "detected_source": "qianji_export",
        "filename": "test.csv",
        "row_count": 50,
        "uploaded_at": "2026-06-06T10:00:00Z",
    })
    mock.submit_balance = AsyncMock(return_value={
        "provided": True,
        "account_count": 3,
        "liability_count": 2,
    })
    mock.trigger_reconcile = AsyncMock(return_value={
        "task_id": "tsk_001",
        "status": "completed",
        "summary": {
            "month": "2026-05",
            "qianji_filtered": 100,
            "wechat_filtered": 80,
            "alipay_filtered": 50,
            "match_strong": 60,
            "match_medium": 15,
            "match_weak": 5,
            "match_unmatched": 20,
            "missing_count": 10,
            "missing_total": "500.00",
            "processing_time_seconds": 2.5,
        },
    })
    mock.get_task_status = AsyncMock(return_value={
        "task_id": "tsk_20260606_test",
        "user_id": "default",
        "month": "2026-05",
        "status": "files_uploaded",
        "created_at": "2026-06-06T10:00:00Z",
        "updated_at": "2026-06-06T10:10:00Z",
        "completed_at": None,
        "error_message": None,
    })
    mock.download_result_file = AsyncMock(return_value=(b"fake content", "text/csv"))
    mock.close = AsyncMock()

    # 应用覆盖
    for key, value in overrides.items():
        setattr(mock, key, value)

    return mock


# ── /对账 开始 测试 ──────────────────────────────────────────────────────


class TestReconcileStart:
    """创建任务命令测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_start_with_month(self) -> None:
        """指定月份创建任务。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        event = MockEvent(user_id="user123", message_str="/对账 开始 2026-05")

        results = await _collect(plugin.reconcile_start(event))

        # 验证 API 被调用
        client.create_task.assert_called_once_with("2026-05")

        # 验证返回结果包含 task_id
        assert len(results) >= 1
        assert "tsk_20260606_test" in results[0].text

        # 验证会话已创建
        session = plugin.sessions.get("user123")
        assert session is not None
        assert session.task_id == "tsk_20260606_test"
        assert session.month == "2026-05"
        assert session.status == "created"

        await plugin.terminate()

    async def test_start_default_month(self) -> None:
        """不指定月份，默认上月。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        event = MockEvent(user_id="user123", message_str="/对账 开始")

        results = await _collect(plugin.reconcile_start(event))

        # 验证 API 被调用（月份应为上月格式）
        call_month = client.create_task.call_args[0][0]
        assert len(call_month) == 7
        assert call_month[4] == "-"

        await plugin.terminate()

    async def test_start_invalid_month(self) -> None:
        """无效月份格式。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        event = MockEvent(user_id="user123", message_str="/对账 开始 badmonth")

        results = await _collect(plugin.reconcile_start(event, month="badmonth"))

        # API 不应被调用
        client.create_task.assert_not_called()

        # 返回错误信息
        assert any("格式错误" in r.text for r in results)

        await plugin.terminate()

    async def test_start_service_unavailable(self) -> None:
        """服务不可用时的错误消息。"""
        client = _setup_client_mock(health_check=AsyncMock(return_value=False))
        plugin = _make_plugin(client_mock=client)
        event = MockEvent(user_id="user123", message_str="/对账 开始 2026-05")

        results = await _collect(plugin.reconcile_start(event))

        # 返回服务不可用消息
        assert any("不可用" in r.text for r in results)

        await plugin.terminate()

    async def test_start_overwrites_old_session(self) -> None:
        """创建新任务覆盖旧会话。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)

        # 第一次创建
        event1 = MockEvent(user_id="user123", message_str="/对账 开始 2026-05")
        await _collect(plugin.reconcile_start(event1, month="2026-05"))

        # 第二次创建（覆盖）
        event2 = MockEvent(user_id="user123", message_str="/对账 开始 2026-06")
        client.create_task = AsyncMock(return_value={
            "task_id": "tsk_20260606_new",
            "user_id": "default",
            "month": "2026-06",
            "status": "created",
            "created_at": "...",
            "updated_at": "...",
            "completed_at": None,
            "error_message": None,
        })
        await _collect(plugin.reconcile_start(event2, month="2026-06"))

        session = plugin.sessions.get("user123")
        assert session is not None
        assert session.task_id == "tsk_20260606_new"
        assert session.month == "2026-06"

        await plugin.terminate()


# ── /对账 状态 测试 ──────────────────────────────────────────────────────


class TestReconcileStatus:
    """状态查询命令测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_status_no_session(self) -> None:
        """无活跃会话时的提示。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        event = MockEvent(user_id="user123", message_str="/对账 状态")

        results = await _collect(plugin.reconcile_status(event))
        assert any("暂无" in r.text for r in results)

        await plugin.terminate()

    async def test_status_with_session(self) -> None:
        """有会话时显示状态。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)

        # 先创建任务
        event1 = MockEvent(user_id="user123", message_str="/对账 开始 2026-05")
        await _collect(plugin.reconcile_start(event1))

        # 状态查询
        event2 = MockEvent(user_id="user123", message_str="/对账 状态")
        results = await _collect(plugin.reconcile_status(event2))

        text = "".join(r.text for r in results if r.type == "text")
        assert "tsk_20260606_test" in text
        assert "2026-05" in text

        await plugin.terminate()


# ── /对账 余额 测试 ──────────────────────────────────────────────────────


class TestReconcileBalance:
    """余额提交命令测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_balance_two_step(self) -> None:
        """Two-step 余额提交：先命令，后文本。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)

        # 创建任务
        event1 = MockEvent(user_id="user123", message_str="/对账 开始 2026-05")
        await _collect(plugin.reconcile_start(event1))

        # Step 1: /对账 余额（无内联文本）
        event2 = MockEvent(user_id="user123", message_str="/对账 余额")
        results1 = await _collect(plugin.reconcile_balance(event2))

        assert any("余额" in r.text for r in results1)
        # 验证 awaiting_balance 标志已设置
        assert plugin.sessions.is_awaiting_balance("user123") is True

        # Step 2: 发送余额文本（通过 on_message）
        event3 = MockEvent(
            user_id="user123",
            message_str="本月实际余额：\n总资产：10000.00\n微信余额：500.00",
        )
        results2 = await _collect(plugin.on_message(event3))

        # 余额已提交
        client.submit_balance.assert_called_once()
        assert any("已提交" in r.text for r in results2)

        await plugin.terminate()

    async def test_balance_no_session(self) -> None:
        """无会话时提交余额。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        event = MockEvent(user_id="user123", message_str="/对账 余额")

        results = await _collect(plugin.reconcile_balance(event))
        assert any("暂无" in r.text for r in results)

        await plugin.terminate()

    async def test_balance_already_submitted(self) -> None:
        """已提交后不允许重复。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)

        # 创建任务 + 已提交余额
        plugin.sessions.create("user123", "tsk_001", "2026-05")
        plugin.sessions.set_balance_submitted("user123")

        event = MockEvent(user_id="user123", message_str="/对账 余额")
        results = await _collect(plugin.reconcile_balance(event))

        assert any("不允许" in r.text or "已提交" in r.text for r in results)

        await plugin.terminate()


# ── /对账 执行 测试 ──────────────────────────────────────────────────────


class TestReconcileExecute:
    """对账执行命令测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_execute_missing_files(self) -> None:
        """缺少文件时触发对账。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)

        # 创建任务但不传文件
        plugin.sessions.create("user123", "tsk_001", "2026-05")
        plugin.sessions.update_status("user123", "files_uploaded")

        event = MockEvent(user_id="user123", message_str="/对账 执行")
        results = await _collect(plugin.reconcile_execute(event))

        assert any("缺少" in r.text for r in results)
        client.trigger_reconcile.assert_not_called()

        await plugin.terminate()

    async def test_execute_success(self) -> None:
        """对账成功 → 摘要 + 结果文件。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)

        # 创建任务 + 所有文件 + 余额
        plugin.sessions.create("user123", "tsk_001", "2026-05")
        plugin.sessions.update_status("user123", "files_uploaded")
        for role in ["qianji_export", "wechat", "alipay", "qianji_import_template"]:
            plugin.sessions.add_uploaded_role("user123", role)
        # 确保状态回到 files_uploaded（add_uploaded_role 会设置）
        plugin.sessions.update_status("user123", "files_uploaded")

        event = MockEvent(user_id="user123", message_str="/对账 执行")
        results = await _collect(plugin.reconcile_execute(event))

        # 验证 API 被调用
        client.trigger_reconcile.assert_called_once_with("tsk_001")

        # 验证有摘要文本
        has_summary = any("对账完成" in r.text for r in results if r.type == "text")
        assert has_summary

        # 验证下载了结果文件
        assert client.download_result_file.call_count >= 2

        # 验证状态更新
        session = plugin.sessions.get("user123")
        assert session.status == "completed"

        await plugin.terminate()

    async def test_execute_no_session(self) -> None:
        """无会话时触发对账。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        event = MockEvent(user_id="user123", message_str="/对账 执行")

        results = await _collect(plugin.reconcile_execute(event))
        assert any("暂无" in r.text for r in results)

        await plugin.terminate()

    async def test_execute_service_unavailable(self) -> None:
        """服务不可用时触发对账。"""
        client = _setup_client_mock(health_check=AsyncMock(return_value=False))
        plugin = _make_plugin(client_mock=client)

        plugin.sessions.create("user123", "tsk_001", "2026-05")
        plugin.sessions.update_status("user123", "files_uploaded")
        for role in ["qianji_export", "wechat", "alipay", "qianji_import_template"]:
            plugin.sessions.add_uploaded_role("user123", role)
        plugin.sessions.update_status("user123", "files_uploaded")

        event = MockEvent(user_id="user123", message_str="/对账 执行")
        results = await _collect(plugin.reconcile_execute(event))

        assert any("不可用" in r.text for r in results)
        client.trigger_reconcile.assert_not_called()

        await plugin.terminate()

    async def test_execute_api_error(self) -> None:
        """对账 API 错误。"""
        client = _setup_client_mock(
            trigger_reconcile=AsyncMock(
                side_effect=FinanceCoreError(status_code=500, detail="内部错误", error_type="internal_error")
            )
        )
        plugin = _make_plugin(client_mock=client)

        plugin.sessions.create("user123", "tsk_001", "2026-05")
        plugin.sessions.update_status("user123", "files_uploaded")
        for role in ["qianji_export", "wechat", "alipay", "qianji_import_template"]:
            plugin.sessions.add_uploaded_role("user123", role)
        plugin.sessions.update_status("user123", "files_uploaded")

        event = MockEvent(user_id="user123", message_str="/对账 执行")
        results = await _collect(plugin.reconcile_execute(event))

        # 验证状态标记为失败
        session = plugin.sessions.get("user123")
        assert session.status == "failed"

        # 验证返回错误消息（脱敏）
        assert any("失败" in r.text or "重试" in r.text for r in results)

        await plugin.terminate()


# ── /对账 取消 测试 ──────────────────────────────────────────────────────


class TestReconcileCancel:
    """取消命令测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_cancel_with_session(self) -> None:
        """取消活跃会话。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        plugin.sessions.create("user123", "tsk_001", "2026-05")

        event = MockEvent(user_id="user123", message_str="/对账 取消")
        results = await _collect(plugin.reconcile_cancel(event))

        assert any("已取消" in r.text for r in results)
        assert plugin.sessions.get("user123") is None

        await plugin.terminate()

    async def test_cancel_no_session(self) -> None:
        """无会话时取消。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        event = MockEvent(user_id="user123", message_str="/对账 取消")

        results = await _collect(plugin.reconcile_cancel(event))
        assert any("暂无" in r.text for r in results)

        await plugin.terminate()


# ── /帮助 测试 ────────────────────────────────────────────────────────────


class TestHelp:
    """帮助命令测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_help(self) -> None:
        """帮助命令返回完整帮助。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        event = MockEvent(user_id="user123", message_str="/帮助")

        results = await _collect(plugin.show_help(event))
        assert len(results) >= 1
        text = results[0].text
        assert "/对账" in text
        assert "/帮助" in text

        await plugin.terminate()


# ── 文件消息处理测试 ──────────────────────────────────────────────────────


class TestFileMessage:
    """文件消息监听处理测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_file_with_no_session_auto_creates(self) -> None:
        """无会话时发送文件 → 自动创建任务并上传。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)

        file_comp = MockFileComponent(
            file=None, url="http://example.com/test.csv", name="qianji_2026-05.csv"
        )

        # Mock _download_file_content 返回内容
        async def mock_download(file_comp):
            return b"col1,col2\n1,2\n3,4", "qianji_2026-05.csv"
        plugin._download_file_content = mock_download

        event = MockEvent(
            user_id="user123",
            message_str="",
            message_chain=[file_comp],
        )

        results = await _collect(plugin.on_message(event))

        # 验证任务创建
        client.create_task.assert_called_once()
        # 验证文件上传
        client.upload_file.assert_called_once()

        # 验证返回确认消息
        assert any("已接收" in r.text for r in results if r.type == "text")

        # 验证会话已创建
        session = plugin.sessions.get("user123")
        assert session is not None

        await plugin.terminate()

    async def test_file_download_failed(self) -> None:
        """文件下载失败。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)
        plugin.sessions.create("user123", "tsk_001", "2026-05")

        file_comp = MockFileComponent(file=None, url=None, name="test.csv")

        event = MockEvent(
            user_id="user123",
            message_str="",
            message_chain=[file_comp],
        )

        results = await _collect(plugin.on_message(event))
        assert any("获取失败" in r.text for r in results if r.type == "text")

        await plugin.terminate()


# ── 集成流程测试 ──────────────────────────────────────────────────────────


class TestFullFlow:
    """完整对账流程端到端测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_full_reconcile_flow(self) -> None:
        """模拟完整的对账流程：开始 → 上传文件 → 提交余额 → 执行。"""
        client = _setup_client_mock()
        plugin = _make_plugin(client_mock=client)

        # 1. 创建任务
        event = MockEvent(user_id="user123", message_str="/对账 开始 2026-05")
        results = await _collect(plugin.reconcile_start(event))
        assert any("已创建" in r.text for r in results if r.type == "text")

        # 2. 上传四个文件（模拟）
        for role, filename in [
            ("qianji_export", "qianji.csv"),
            ("wechat", "wechat.xlsx"),
            ("alipay", "alipay.csv"),
            ("qianji_import_template", "template.csv"),
        ]:
            client.upload_file = AsyncMock(return_value={
                "file_id": f"f_{role}",
                "role": role,
                "detected_source": role,
                "filename": filename,
                "row_count": 30,
                "uploaded_at": "2026-06-06T10:00:00Z",
            })

            file_comp = MockFileComponent(file="/tmp/test.csv", name=filename)
            async def mock_download(fc, fn=filename):
                return b"data", fn
            plugin._download_file_content = mock_download

            event_file = MockEvent(
                user_id="user123", message_str="", message_chain=[file_comp],
            )
            await _collect(plugin.on_message(event_file))

        # 3. 提交余额
        plugin.sessions.clear_awaiting_balance("user123")
        event_balance = MockEvent(
            user_id="user123",
            message_str="本月实际余额：\n总资产：10000.00",
        )
        plugin.sessions.set_awaiting_balance("user123")
        await _collect(plugin.on_message(event_balance))

        # 验证余额已提交
        session = plugin.sessions.get("user123")
        assert session.balance_submitted is True

        # 4. 触发对账
        plugin.sessions.update_status("user123", "files_uploaded")
        # 确保所有文件已上传
        for role in ["qianji_export", "wechat", "alipay", "qianji_import_template"]:
            if role not in session.uploaded_roles:
                plugin.sessions.add_uploaded_role("user123", role)
        plugin.sessions.update_status("user123", "files_uploaded")

        client.download_result_file = AsyncMock(return_value=(b"result data", "text/csv"))
        event_exec = MockEvent(user_id="user123", message_str="/对账 执行")
        results = await _collect(plugin.reconcile_execute(event_exec))

        # 验证对账完成
        assert any("对账完成" in r.text for r in results if r.type == "text")
        session = plugin.sessions.get("user123")
        assert session.status == "completed"

        await plugin.terminate()
