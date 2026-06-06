"""FinanceCoreClient 单元测试。

使用 MockTransport 模拟 HTTP 响应，不需要实际运行 finance-core 服务。
"""

from __future__ import annotations

import json

import httpx
import pytest

from astrbot_plugin.finance_core_client import (
    FinanceCoreClient,
    FinanceCoreError,
    _sanitize_detail,
)

from .conftest import MockTransport


# ── 脱敏测试 ─────────────────────────────────────────────────────────────


class TestSanitizeDetail:
    """脱敏函数测试。"""

    def test_removes_file_paths(self) -> None:
        """移除 /tmp 文件路径。"""
        result = _sanitize_detail("错误在 /tmp/finance_core_uploads/tsk_001/file.csv")
        assert "/tmp/finance_core_uploads" not in result

    def test_removes_connection_strings(self) -> None:
        """移除数据库连接串。"""
        result = _sanitize_detail(
            "连接 postgresql+asyncpg://user:pass@localhost:5433/db 失败"
        )
        assert "postgresql" not in result

    def test_preserves_safe_text(self) -> None:
        """保留安全的错误文本。"""
        result = _sanitize_detail("任务不存在: tsk_001")
        assert "任务不存在" in result


# ── Helpers ──────────────────────────────────────────────────────────────


def _make_client(
    base_url: str = "http://test-core:8900",
    timeout: int = 30,
) -> FinanceCoreClient:
    """创建测试用 FinanceCoreClient。"""
    return FinanceCoreClient(base_url=base_url, timeout=timeout)


async def _client_with_transport(
    transport: MockTransport,
    base_url: str = "http://test-core:8900",
) -> FinanceCoreClient:
    """创建使用 MockTransport 的 FinanceCoreClient。"""
    client = _make_client(base_url)
    client._client = httpx.AsyncClient(transport=transport)
    return client


# ── Health Check ─────────────────────────────────────────────────────────


class TestHealthCheck:
    """health_check() 测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_success(self) -> None:
        """200 响应 → True。"""
        transport = MockTransport()
        transport.add_response("GET", "/health", status=200, json={"status": "ok"})
        client = await _client_with_transport(transport)
        assert await client.health_check() is True
        await client.close()

    async def test_service_unavailable(self) -> None:
        """连接失败 → False。"""
        transport = MockTransport()
        transport.add_response("GET", "/health", status=500, json={})
        client = await _client_with_transport(transport)
        assert await client.health_check() is False
        await client.close()

    async def test_non_200(self) -> None:
        """非 200 响应 → False。"""
        transport = MockTransport()
        transport.add_response("GET", "/health", status=503, json={})
        client = await _client_with_transport(transport)
        assert await client.health_check() is False
        await client.close()


# ── Create Task ──────────────────────────────────────────────────────────


class TestCreateTask:
    """create_task() 测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_success(self) -> None:
        """创建任务成功。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks",
            status=201,
            json={
                "task_id": "tsk_20260606_abc123",
                "user_id": "default",
                "month": "2026-05",
                "status": "created",
                "created_at": "2026-06-06T10:00:00Z",
                "updated_at": "2026-06-06T10:00:00Z",
                "completed_at": None,
                "error_message": None,
            },
        )
        client = await _client_with_transport(transport)
        result = await client.create_task("2026-05")
        assert result["task_id"] == "tsk_20260606_abc123"
        assert result["month"] == "2026-05"
        assert result["status"] == "created"
        await client.close()

    async def test_bad_request(self) -> None:
        """无效月份 → FinanceCoreError。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks",
            status=400,
            json={"detail": "无效月份", "error_type": "bad_request"},
        )
        client = await _client_with_transport(transport)
        with pytest.raises(FinanceCoreError) as exc_info:
            await client.create_task("invalid")
        assert exc_info.value.status_code == 400
        await client.close()


# ── Upload File ──────────────────────────────────────────────────────────


class TestUploadFile:
    """upload_file() 测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_success(self) -> None:
        """上传文件成功。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks/tsk_001/files",
            status=201,
            json={
                "file_id": "f_abc123",
                "role": "qianji_export",
                "detected_source": "qianji_export",
                "filename": "test.csv",
                "row_count": 50,
                "uploaded_at": "2026-06-06T10:00:00Z",
            },
        )
        client = await _client_with_transport(transport)
        result = await client.upload_file(
            "tsk_001", "test.csv", b"col1,col2\n1,2\n3,4", role=None,
        )
        assert result["role"] == "qianji_export"
        assert result["row_count"] == 50
        await client.close()

    async def test_duplicate_file_409(self) -> None:
        """重复上传 → FinanceCoreError(409)。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks/tsk_001/files",
            status=409,
            json={"detail": "该角色文件已上传", "error_type": "conflict"},
        )
        client = await _client_with_transport(transport)
        with pytest.raises(FinanceCoreError) as exc_info:
            await client.upload_file("tsk_001", "test.csv", b"data", role="wechat")
        assert exc_info.value.status_code == 409
        await client.close()

    async def test_unrecognized_format_415(self) -> None:
        """无法识别的格式 → FinanceCoreError(415)。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks/tsk_001/files",
            status=415,
            json={"detail": "文件类型识别失败", "error_type": "unsupported_media_type"},
        )
        client = await _client_with_transport(transport)
        with pytest.raises(FinanceCoreError) as exc_info:
            await client.upload_file("tsk_001", "bad.bin", b"not a bill file")
        assert exc_info.value.status_code == 415
        await client.close()

    async def test_with_role(self) -> None:
        """指定 role 上传。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks/tsk_001/files",
            status=201,
            json={
                "file_id": "f_xyz",
                "role": "wechat",
                "detected_source": "wechat",
                "filename": "wechat.xlsx",
                "row_count": 30,
                "uploaded_at": "2026-06-06T10:00:00Z",
            },
        )
        client = await _client_with_transport(transport)
        result = await client.upload_file(
            "tsk_001", "wechat.xlsx", b"fake xlsx content", role="wechat",
        )
        assert result["role"] == "wechat"
        await client.close()


# ── Submit Balance ───────────────────────────────────────────────────────


class TestSubmitBalance:
    """submit_balance() 测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_success(self) -> None:
        """提交余额成功。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks/tsk_001/balance",
            status=200,
            json={
                "provided": True,
                "account_count": 3,
                "liability_count": 2,
            },
        )
        client = await _client_with_transport(transport)
        result = await client.submit_balance(
            "tsk_001", "本月实际余额：\n总资产：10000.00\n..."
        )
        assert result["provided"] is True
        assert result["account_count"] == 3
        assert result["liability_count"] == 2
        await client.close()

    async def test_parse_failure(self) -> None:
        """余额解析失败 → FinanceCoreError(400)。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks/tsk_001/balance",
            status=400,
            json={"detail": "余额文本解析失败: 缺少总资产", "error_type": "bad_request"},
        )
        client = await _client_with_transport(transport)
        with pytest.raises(FinanceCoreError) as exc_info:
            await client.submit_balance("tsk_001", "无效余额文本")
        assert exc_info.value.status_code == 400
        await client.close()


# ── Trigger Reconcile ────────────────────────────────────────────────────


class TestTriggerReconcile:
    """trigger_reconcile() 测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_success(self) -> None:
        """触发对账成功。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks/tsk_001/reconcile",
            status=200,
            json={
                "task_id": "tsk_001",
                "status": "completed",
                "result_files": {
                    "missing_csv": "missing.csv",
                    "report_md": "report.md",
                },
                "summary": {
                    "month": "2026-05",
                    "qianji_filtered": 100,
                    "wechat_filtered": 80,
                    "alipay_filtered": 50,
                    "match_strong": 60,
                    "match_medium": 15,
                    "match_weak": 5,
                    "match_unmatched": 20,
                    "missing_count": 15,
                    "missing_total": "1234.56",
                    "processing_time_seconds": 2.5,
                },
            },
        )
        client = await _client_with_transport(transport)
        result = await client.trigger_reconcile("tsk_001")
        assert result["status"] == "completed"
        assert result["summary"]["month"] == "2026-05"
        await client.close()

    async def test_missing_files(self) -> None:
        """缺少文件 → FinanceCoreError。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks/tsk_001/reconcile",
            status=409,
            json={"detail": "缺少必要文件", "error_type": "conflict"},
        )
        client = await _client_with_transport(transport)
        with pytest.raises(FinanceCoreError):
            await client.trigger_reconcile("tsk_001")
        await client.close()

    async def test_with_rules_config(self) -> None:
        """带自定义规则配置的对账。"""
        transport = MockTransport()
        transport.add_response(
            "POST", "/api/v1/tasks/tsk_001/reconcile",
            status=200,
            json={"task_id": "tsk_001", "status": "completed", "summary": None},
        )
        client = await _client_with_transport(transport)
        result = await client.trigger_reconcile(
            "tsk_001", rules_config={"test": "config"},
        )
        assert result["status"] == "completed"
        await client.close()


# ── Get Task Status ──────────────────────────────────────────────────────


class TestGetTaskStatus:
    """get_task_status() 测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_success(self) -> None:
        """获取状态成功。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks/tsk_001",
            status=200,
            json={
                "task_id": "tsk_001",
                "user_id": "default",
                "month": "2026-05",
                "status": "files_uploaded",
                "created_at": "2026-06-06T10:00:00Z",
                "updated_at": "2026-06-06T10:10:00Z",
                "completed_at": None,
                "error_message": None,
            },
        )
        client = await _client_with_transport(transport)
        result = await client.get_task_status("tsk_001")
        assert result is not None
        assert result["status"] == "files_uploaded"
        await client.close()

    async def test_404_returns_none(self) -> None:
        """404 → None。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks/tsk_nonexist",
            status=404,
            json={"detail": "任务不存在", "error_type": "not_found"},
        )
        client = await _client_with_transport(transport)
        result = await client.get_task_status("tsk_nonexist")
        assert result is None
        await client.close()


# ── Get Task Result ──────────────────────────────────────────────────────


class TestGetTaskResult:
    """get_task_result() 测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_success(self) -> None:
        """获取结果成功。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks/tsk_001/result",
            status=200,
            json={"month": "2026-05", "status": "completed", "counts": {"total": 100}},
        )
        client = await _client_with_transport(transport)
        result = await client.get_task_result("tsk_001")
        assert result is not None
        assert result["month"] == "2026-05"
        await client.close()

    async def test_404_returns_none(self) -> None:
        """404 → None。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks/tsk_001/result",
            status=404,
            json={"detail": "结果不存在", "error_type": "not_found"},
        )
        client = await _client_with_transport(transport)
        result = await client.get_task_result("tsk_001")
        assert result is None
        await client.close()


# ── Download Result File ─────────────────────────────────────────────────


class TestDownloadResultFile:
    """download_result_file() 测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_success_csv(self) -> None:
        """下载 CSV 成功。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks/tsk_001/files/missing_csv/download",
            status=200,
            content=b"col1,col2\nval1,val2\n",
            headers={"content-type": "text/csv"},
        )
        client = await _client_with_transport(transport)
        result = await client.download_result_file("tsk_001", "missing_csv")
        assert result is not None
        content, content_type = result
        assert content == b"col1,col2\nval1,val2\n"
        assert content_type == "text/csv"
        await client.close()

    async def test_success_md(self) -> None:
        """下载 Markdown 报告成功。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks/tsk_001/files/report_md/download",
            status=200,
            content=b"# Report\nContent",
            headers={"content-type": "text/markdown"},
        )
        client = await _client_with_transport(transport)
        result = await client.download_result_file("tsk_001", "report_md")
        assert result is not None
        content, _ = result
        assert b"# Report" in content
        await client.close()

    async def test_404_returns_none(self) -> None:
        """404 → None。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks/tsk_001/files/missing_csv/download",
            status=404,
            json={"detail": "文件不存在", "error_type": "not_found"},
        )
        client = await _client_with_transport(transport)
        result = await client.download_result_file("tsk_001", "missing_csv")
        assert result is None
        await client.close()


# ── List Tasks ───────────────────────────────────────────────────────────


class TestListTasks:
    """list_tasks() 测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_success(self) -> None:
        """列出任务成功。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks",
            status=200,
            json={
                "tasks": [
                    {"task_id": "tsk_001", "month": "2026-05", "status": "completed",
                     "created_at": "...", "completed_at": "..."},
                ],
                "total": 1,
            },
        )
        client = await _client_with_transport(transport)
        result = await client.list_tasks()
        assert result["total"] == 1
        assert len(result["tasks"]) == 1
        await client.close()

    async def test_with_month_filter(self) -> None:
        """按月份筛选。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks",
            status=200,
            json={"tasks": [], "total": 0},
        )
        client = await _client_with_transport(transport)
        result = await client.list_tasks(month="2026-05")
        assert result["total"] == 0
        await client.close()


# ── Error Handling ───────────────────────────────────────────────────────


class TestErrorHandling:
    """错误处理测试。"""
    pytestmark = pytest.mark.asyncio

    async def test_timeout_converts_to_finance_core_error(self) -> None:
        """超时异常转换。"""
        import httpx

        class TimeoutTransport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                raise httpx.TimeoutException("模拟超时")

        client = _make_client("http://test-core:8900", timeout=30)
        client._client = httpx.AsyncClient(transport=TimeoutTransport())
        with pytest.raises(FinanceCoreError) as exc_info:
            await client.get_task_status("tsk_001")
        assert exc_info.value.status_code is None
        await client.close()

    async def test_server_500(self) -> None:
        """500 错误 → FinanceCoreError。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks/tsk_001",
            status=500,
            json={"detail": "内部服务异常", "error_type": "internal_error"},
        )
        client = await _client_with_transport(transport)
        with pytest.raises(FinanceCoreError) as exc_info:
            await client.get_task_status("tsk_001")
        assert exc_info.value.status_code == 500
        assert exc_info.value.error_type == "internal_error"
        await client.close()

    async def test_error_detail_sanitized(self) -> None:
        """错误详情已脱敏。"""
        transport = MockTransport()
        transport.add_response(
            "GET", "/api/v1/tasks/tsk_001",
            status=500,
            json={
                "detail": "处理 /tmp/finance_core_uploads/tsk_001/file.csv 时出错",
                "error_type": "internal_error",
            },
        )
        client = await _client_with_transport(transport)
        with pytest.raises(FinanceCoreError) as exc_info:
            await client.get_task_status("tsk_001")
        # 脱敏后不应包含路径
        assert "/tmp/finance_core_uploads" not in exc_info.value.detail
        await client.close()


# ── URL Construction ─────────────────────────────────────────────────────


class TestUrlConstruction:
    """URL 构建测试。"""

    def test_base_url_trailing_slash_removed(self) -> None:
        """base_url 尾部斜杠被移除。"""
        client = FinanceCoreClient("http://test-core:8900/", timeout=30)
        assert client._base == "http://test-core:8900"

    def test_url_path_construction(self) -> None:
        """URL 路径拼接正确。"""
        client = FinanceCoreClient("http://test-core:8900", timeout=30)
        assert client._url("/tasks") == "http://test-core:8900/api/v1/tasks"
        assert client._url("/tasks/tsk_001") == "http://test-core:8900/api/v1/tasks/tsk_001"


# ── FinanceCoreError Representation ──────────────────────────────────────


class TestFinanceCoreError:
    """FinanceCoreError 类测试。"""

    def test_str_representation(self) -> None:
        """str() 返回 detail。"""
        e = FinanceCoreError(status_code=404, detail="任务不存在", error_type="not_found")
        assert str(e) == "任务不存在"

    def test_minimal_error(self) -> None:
        """最简错误。"""
        e = FinanceCoreError()
        assert e.status_code is None
        assert e.detail == ""
        assert e.error_type == "unknown"
