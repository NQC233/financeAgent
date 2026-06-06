"""finance-core HTTP API 异步客户端。

封装 finance-core 服务的全部 HTTP API 调用，提供统一的错误处理和脱敏。
所有方法均为异步，使用 httpx.AsyncClient 进行请求。
"""

from __future__ import annotations

import re
from typing import Any

import httpx


# ── FinanceCoreError ─────────────────────────────────────────────────────


class FinanceCoreError(Exception):
    """finance-core API 返回错误或服务不可达时抛出。

    所有错误详情已经过脱敏处理，可安全展示给用户。
    """

    def __init__(
        self,
        status_code: int | None = None,
        detail: str = "",
        error_type: str = "unknown",
    ) -> None:
        self.status_code = status_code
        self.detail = detail
        self.error_type = error_type
        super().__init__(detail)


# ── 脱敏 ─────────────────────────────────────────────────────────────────

_SENSITIVE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"/tmp/finance_core_uploads/[a-zA-Z0-9_/-]+"),
    re.compile(r"postgresql\+asyncpg://[^@\s]+@[^/\s]+/[^\s]+"),
    re.compile(r"/[a-zA-Z0-9_/-]*\.(csv|xlsx|json|md)", re.IGNORECASE),
]


def _sanitize_detail(text: str) -> str:
    """移除错误详情中的敏感信息（文件路径、连接串等）。"""
    sanitized = text
    for pattern in _SENSITIVE_PATTERNS:
        sanitized = pattern.sub("[已脱敏]", sanitized)
    return sanitized


# ── FinanceCoreClient ────────────────────────────────────────────────────


class FinanceCoreClient:
    """finance-core 服务 HTTP API 异步客户端。

    用法:
        client = FinanceCoreClient("http://localhost:8900", timeout=180)
        task = await client.create_task("2026-05")
        await client.close()
    """

    def __init__(self, base_url: str, timeout: int = 180) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        """延迟初始化 httpx.AsyncClient，确保在事件循环内创建。"""
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout),
            )
        return self._client

    async def close(self) -> None:
        """关闭 HTTP 客户端，释放连接。"""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # ── 健康检查 ────────────────────────────────────────────────────────

    async def health_check(self) -> bool:
        """GET /health — 检查服务是否可达。"""
        try:
            resp = await self.client.get(f"{self._base}/health")
            return resp.status_code == 200
        except httpx.RequestError:
            return False

    # ── 任务管理 ────────────────────────────────────────────────────────

    async def create_task(self, month: str) -> dict[str, Any]:
        """POST /api/v1/tasks — 创建对账任务。"""
        resp = await self._request(
            "POST",
            "/tasks",
            json={"month": month},
        )
        return resp.json()

    async def list_tasks(self, month: str | None = None) -> dict[str, Any]:
        """GET /api/v1/tasks — 列出任务（可按月份筛选）。"""
        params = {}
        if month:
            params["month"] = month
        resp = await self._request("GET", "/tasks", params=params)
        return resp.json()

    async def get_task_status(self, task_id: str) -> dict[str, Any] | None:
        """GET /api/v1/tasks/{task_id} — 查询任务状态。"""
        try:
            resp = await self._request("GET", f"/tasks/{task_id}")
            return resp.json()
        except FinanceCoreError as e:
            if e.status_code == 404:
                return None
            raise

    # ── 文件上传 ────────────────────────────────────────────────────────

    async def upload_file(
        self,
        task_id: str,
        filename: str,
        content: bytes,
        role: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/v1/tasks/{task_id}/files — 上传账单文件。

        Args:
            task_id: 任务 ID
            filename: 原始文件名
            content: 文件内容（字节）
            role: 文件角色，None 时由服务端自动识别

        Returns:
            FileUploadResponse 字典
        """
        # 推断 MIME 类型
        if filename.endswith(".csv"):
            mime = "text/csv"
        elif filename.endswith(".xlsx"):
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            mime = "application/octet-stream"

        files = {"file": (filename, content, mime)}
        data: dict[str, str] = {}
        if role is not None:
            data["role"] = role

        resp = await self._request(
            "POST",
            f"/tasks/{task_id}/files",
            files=files,
            data=data,
        )
        return resp.json()

    # ── 余额提交 ────────────────────────────────────────────────────────

    async def submit_balance(
        self, task_id: str, balance_text: str,
    ) -> dict[str, Any]:
        """POST /api/v1/tasks/{task_id}/balance — 提交余额文本。

        Returns:
            BalanceResponse 字典
        """
        resp = await self._request(
            "POST",
            f"/tasks/{task_id}/balance",
            json={"balance_text": balance_text},
        )
        return resp.json()

    # ── 对账触发 ────────────────────────────────────────────────────────

    async def trigger_reconcile(
        self,
        task_id: str,
        rules_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """POST /api/v1/tasks/{task_id}/reconcile — 触发对账计算。

        注意：对账可能耗时较长（大文件），使用配置的超时时间。

        Returns:
            ReconcileResponse 字典
        """
        body: dict[str, Any] = {}
        if rules_config is not None:
            body["rules_config"] = rules_config

        resp = await self._request(
            "POST",
            f"/tasks/{task_id}/reconcile",
            json=body,
        )
        return resp.json()

    # ── 结果获取 ────────────────────────────────────────────────────────

    async def get_task_result(self, task_id: str) -> dict[str, Any] | None:
        """GET /api/v1/tasks/{task_id}/result — 获取对账结果 JSON。"""
        try:
            resp = await self._request("GET", f"/tasks/{task_id}/result")
            return resp.json()
        except FinanceCoreError as e:
            if e.status_code == 404:
                return None
            raise

    async def download_result_file(
        self, task_id: str, file_id: str,
    ) -> tuple[bytes, str] | None:
        """GET /api/v1/tasks/{task_id}/files/{file_id}/download — 下载结果文件。

        Args:
            task_id: 任务 ID
            file_id: 文件标识（missing_csv, report_md, summary_json）

        Returns:
            (content_bytes, content_type) 元组，404 时返回 None
        """
        try:
            resp = await self._request(
                "GET",
                f"/tasks/{task_id}/files/{file_id}/download",
            )
            content_type = resp.headers.get("content-type", "application/octet-stream")
            return resp.content, content_type
        except FinanceCoreError as e:
            if e.status_code == 404:
                return None
            raise

    # ── 内部方法 ────────────────────────────────────────────────────────

    def _url(self, path: str) -> str:
        """构建完整 API URL。"""
        return f"{self._base}/api/v1{path}"

    async def _request(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> httpx.Response:
        """统一请求分发器。

        捕获所有 httpx 异常，转换为 FinanceCoreError。
        处理 HTTP 4xx/5xx 响应，提取并脱敏错误信息。
        """
        url = self._url(path)

        try:
            resp = await self.client.request(method, url, **kwargs)
        except httpx.TimeoutException:
            raise FinanceCoreError(
                status_code=None,
                detail="请求超时，对账服务响应过慢，请稍后重试。",
                error_type="timeout",
            )
        except httpx.ConnectError:
            raise FinanceCoreError(
                status_code=None,
                detail="无法连接到对账服务。",
                error_type="connection_error",
            )
        except httpx.RequestError as e:
            raise FinanceCoreError(
                status_code=None,
                detail=f"网络请求异常: {_sanitize_detail(str(e))}",
                error_type="network_error",
            )

        # HTTP 错误响应
        if resp.status_code >= 400:
            detail = "未知错误"
            error_type = "internal_error"

            try:
                body = resp.json()
                detail = str(body.get("detail", detail))
                error_type = str(body.get("error_type", error_type))
            except (ValueError, KeyError):
                # 非 JSON 响应体，使用 HTTP reason phrase
                detail = f"HTTP {resp.status_code}"

            raise FinanceCoreError(
                status_code=resp.status_code,
                detail=_sanitize_detail(detail),
                error_type=error_type,
            )

        return resp
