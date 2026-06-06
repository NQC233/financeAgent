"""AstrBot 插件测试共享 fixtures 和工具函数。"""

from __future__ import annotations

import sys
import os
from typing import Any
from unittest.mock import MagicMock

import pytest
from httpx import Request, Response, AsyncBaseTransport


# 确保 astrbot_plugin 可导入
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

# ── Mock astrbot 模块 ─────────────────────────────────────────────────────


def _setup_mock_astrbot() -> None:
    """在 sys.modules 中创建模拟的 astrbot 模块，避免在测试环境中因缺少 astrobt 而导入失败。"""

    # ── 创建身份装饰器：保持被装饰函数不变 ──────────────────────────────
    def _identity_decorator(*args, **kwargs):
        """身份装饰器：@decorator 或 @decorator(args) 都返回原函数。"""
        if len(args) == 1 and callable(args[0]) and not kwargs:
            return args[0]
        return lambda f: f

    class _CommandGroup:
        """模拟 AstrBot 命令组。

        - .command(name) → 返回身份装饰器
        - .group(name) → 返回 _CommandGroupDecorator（可作为装饰器，生成子组）

        用作装饰器时（__call__），返回自身（所以 reconcile_group 本身是一个 _CommandGroup）。
        """

        def __init__(self, name: str = ""):
            self.name = name

        def __call__(self, func):
            # 作为装饰器使用：@reconcile_group.command("开始")
            # 这里 reconcile_group 是 _CommandGroup，调用 .command("开始") 返回 _identity_decorator
            # 所以不会走到这里。但当 _CommandGroup 作为 @filter.command_group("对账") 的返回值时，
            # _CommandGroupDecorator.__call__ 将其自身（包含 func 引用）返回。
            return func

        def command(self, name: str):
            return _identity_decorator

        def group(self, name: str):
            return _CommandGroupDecorator(_CommandGroup(name))

    class _CommandGroupDecorator:
        """command_group("对账") 返回此对象。

        用作装饰器：@filter.command_group("对账") → 调用 __call__(func)
        返回一个 _CommandGroup 实例（所以 reconcile_group 是 _CommandGroup）。
        """

        def __init__(self, group: _CommandGroup):
            self._group = group

        def __call__(self, func):
            # 将原函数保存在 group 上（便于测试时访问）
            self._group._func = func
            return self._group

        def command(self, name: str):
            return _identity_decorator

        def group(self, name: str):
            return _CommandGroupDecorator(_CommandGroup(name))

    class _FilterModule:
        """模拟 astrbot.api.event.filter 模块。"""

        @staticmethod
        def command(name: str, **kwargs):
            return _identity_decorator

        @staticmethod
        def command_group(name: str):
            grp = _CommandGroup(name)
            return _CommandGroupDecorator(grp)

        @staticmethod
        def event_message_type(event_type):
            return _identity_decorator

        @staticmethod
        def permission_type(perm_type):
            return _identity_decorator

        @staticmethod
        def platform_adapter_type(adapter_type):
            return _identity_decorator

        class EventMessageType:
            ALL = "all"
            PRIVATE_MESSAGE = "private_message"
            GROUP_MESSAGE = "group_message"

        class PermissionType:
            ADMIN = "admin"

        class PlatformAdapterType:
            AIOCQHTTP = "aiocqhttp"
            ALL = "all"

    if "astrbot" not in sys.modules:
        _astrbot = MagicMock()
        _astrbot.api = MagicMock()
        _astrbot.api.event = MagicMock()
        _astrbot.api.event.filter = _FilterModule()
        _astrbot.api.star.Context = type("Context", (object,), {})
        _astrbot.api.event.AstrMessageEvent = type("AstrMessageEvent", (object,), {})
        class _MockStar:
            """模拟 AstrBot Star 基类。"""
            def __init__(self, context: Any, config: dict | None = None) -> None:
                self.context = context
                self.config = config

        _astrbot.api.star.Star = _MockStar
        _astrbot.api.message_components = MagicMock()
        class _MockFile:
            """模拟 AstrBot File 组件。"""
            def __init__(self, file: str | None = None, name: str = "", url: str | None = None, **kwargs):
                self.file = file
                self.name = name
                self.url = url

        class _MockPlain:
            """模拟 AstrBot Plain 组件。"""
            def __init__(self, text: str = "", **kwargs):
                self.text = text

        _astrbot.api.message_components.File = _MockFile
        _astrbot.api.message_components.Plain = _MockPlain
        _astrbot.api.logger = MagicMock()

        sys.modules["astrbot"] = _astrbot
        sys.modules["astrbot.api"] = _astrbot.api
        sys.modules["astrbot.api.event"] = _astrbot.api.event
        sys.modules["astrbot.api.event.filter"] = _astrbot.api.event.filter
        sys.modules["astrbot.api.star"] = _astrbot.api.star
        sys.modules["astrbot.api.message_components"] = _astrbot.api.message_components


_setup_mock_astrbot()


# ── Mock HTTP Transport ──────────────────────────────────────────────────


class MockTransport(AsyncBaseTransport):
    """模拟 httpx 的 HTTP transport，用于 FinanceCoreClient 单元测试。

    用法:
        transport = MockTransport()
        transport.add_response("POST", "/api/v1/tasks", status=201, json={...})
        transport.add_response("GET", "/api/v1/tasks/tsk_xxx", status=200, json={...})

        async with httpx.AsyncClient(transport=transport) as client:
            ...
    """

    def __init__(self) -> None:
        super().__init__()
        self._routes: dict[tuple[str, str], Response] = {}
        self._default_response = Response(500, json={"detail": "未配置的 mock 路由"})

    def add_response(
        self,
        method: str,
        url_path: str,
        status: int = 200,
        json: dict[str, Any] | None = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        """注册一个 mock 响应。"""
        key = (method.upper(), url_path)
        merged_headers = {"content-type": "application/json", **(headers or {})}
        if json is not None:
            self._routes[key] = Response(
                status,
                json=json,
                headers=merged_headers,
            )
        elif content is not None:
            self._routes[key] = Response(
                status,
                content=content,
                headers=merged_headers,
            )
        else:
            self._routes[key] = Response(status, headers=merged_headers)

    async def handle_async_request(self, request: Request) -> Response:
        """处理异步请求（httpx.AsyncClient 的 transport 接口）。"""
        key = (request.method.upper(), request.url.path)
        response = self._routes.get(key)
        if response is not None:
            return response
        # 尝试前缀匹配（针对带 task_id 的路径）
        for (method, path), resp in self._routes.items():
            if method == request.method.upper() and self._path_matches(
                path, request.url.path
            ):
                return resp
        return self._default_response

    @staticmethod
    def _path_matches(pattern: str, actual: str) -> bool:
        """简单路径匹配：支持 {param} 占位符。"""
        pattern_parts = pattern.strip("/").split("/")
        actual_parts = actual.strip("/").split("/")
        if len(pattern_parts) != len(actual_parts):
            return False
        for p, a in zip(pattern_parts, actual_parts):
            if p.startswith("{") and p.endswith("}"):
                continue
            if p != a:
                return False
        return True


# ── Fixtures ─────────────────────────────────────────────────────────────


@pytest.fixture
def plugin_config() -> dict[str, Any]:
    """默认插件配置。"""
    return {
        "finance_core_url": "http://test-core:8900",
        "finance_core_timeout": 30,
    }


@pytest.fixture
def fmt() -> Any:
    """MessageFormatter 实例。"""
    from astrbot_plugin.message_formatter import MessageFormatter
    return MessageFormatter()


@pytest.fixture
def session_manager() -> Any:
    """SessionManager 实例。"""
    from astrbot_plugin.session_manager import SessionManager
    return SessionManager()
