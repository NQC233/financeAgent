"""AstrBot 插件入口：FinanceReconcilePlugin。

通过 QQ 私聊接收账单文件和余额文本，调用 finance-core 服务完成对账，
返回脱敏摘要和结果文件。插件层不包含任何核心对账逻辑。
"""

from __future__ import annotations

import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star
from astrbot.api import logger
from astrbot.api.message_components import File as CompFile
from astrbot.api.message_components import Plain

from .finance_core_client import FinanceCoreClient, FinanceCoreError
from .session_manager import SessionManager
from .message_formatter import MessageFormatter


# ── 月份工具函数 ────────────────────────────────────────────────────────


def _last_month() -> str:
    """返回上个月的 YYYY-MM 格式字符串。"""
    now = datetime.now(timezone.utc)
    if now.month == 1:
        return f"{now.year - 1}-12"
    return f"{now.year}-{now.month - 1:02d}"


def _infer_month_from_filename(filename: str) -> str | None:
    """从文件名中提取 YYYY-MM 格式的月份。"""
    match = re.search(r"(\d{4})-(\d{2})", filename)
    if match:
        year, m = match.groups()
        if 1 <= int(m) <= 12:
            return f"{year}-{m}"
    return None


_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _validate_month(month: str) -> str | None:
    """验证并规范化月份字符串，无效时返回 None。"""
    month = month.strip()
    if _MONTH_RE.match(month):
        return month
    return None


# ── 文本消息类型检测 ────────────────────────────────────────────────────


def _looks_like_balance_text(text: str) -> bool:
    """检测文本是否像是余额文本格式。"""
    return "总资产" in text or "本月实际余额" in text


def _extract_balance_after_command(message_str: str) -> str | None:
    """从命令消息中提取命令之后的余额文本。

    AstrBot 命令组子命令触发时，event.message_str 可能包含完整原始消息
    （含命令前缀 "/对账 余额"），也可能只包含命令之后的文本。
    这里兼容两种情况：尝试剥离命令前缀后检测余额关键词。
    """
    text = message_str.strip()
    if not text:
        return None

    # 剥离可能的命令前缀（兼容 AstrBot 不自动剥离前缀的情况）
    # 匹配 "/对账 余额" 或 "/对账 余额\n..." 等模式
    cleaned = re.sub(r"^/\s*对账\s+余额\s*[\n\r]*", "", text, count=1).strip()

    if _looks_like_balance_text(cleaned):
        return cleaned
    return None


# ── 文件组件处理 ────────────────────────────────────────────────────────


def _has_file_component(message_obj: Any) -> list[Any]:
    """从消息对象中提取所有 File 组件。"""
    if not hasattr(message_obj, "message"):
        return []
    chain = message_obj.message
    if not chain:
        return []
    files = []
    for comp in chain:
        # AstrBot 的 File 组件类型检查：检查类型名或是否具有 file/url 属性
        type_name = type(comp).__name__
        if type_name == "File" or hasattr(comp, "file"):
            files.append(comp)
    return files


def _get_file_attrs(file_comp: Any) -> tuple[str | None, str | None, str | None]:
    """从 AstrBot File 组件提取属性。

    Returns:
        (local_path, url, filename)
    """
    local_path = getattr(file_comp, "file", None)
    url = getattr(file_comp, "url", None)
    name = getattr(file_comp, "name", None)
    return local_path, url, name


# ── 插件类 ──────────────────────────────────────────────────────────────


class FinanceReconcilePlugin(Star):
    """财务核对助手 AstrBot 插件。

    命令：
    - /对账 开始 [YYYY-MM]  — 创建对账任务
    - /对账 状态             — 查询任务状态
    - /对账 余额             — 提交余额文本
    - /对账 执行             — 触发对账
    - /对账 取消             — 取消任务
    - /帮助                  — 显示帮助
    """

    def __init__(self, context: Context, config: dict[str, Any] | None = None) -> None:
        super().__init__(context)
        if config is None:
            config = {}

        self.config = config
        self.client = FinanceCoreClient(
            base_url=config.get("finance_core_url", "http://localhost:8900"),
            timeout=config.get("finance_core_timeout", 180),
        )
        self.sessions = SessionManager()
        self.fmt = MessageFormatter()

        logger.info(
            "财务核对插件已初始化 finance_core_url=%s timeout=%d",
            config.get("finance_core_url", "http://localhost:8900"),
            config.get("finance_core_timeout", 180),
        )

    # ── 生命周期 ──────────────────────────────────────────────────────

    async def terminate(self) -> None:
        """插件卸载时清理资源。"""
        await self.client.close()
        logger.info("财务核对插件已卸载")

    # ── /对账 命令组 ──────────────────────────────────────────────────

    @filter.command_group("对账")
    async def reconcile_group(self, event: AstrMessageEvent) -> None:
        """财务核对相关命令。"""
        pass

    @reconcile_group.command("开始")
    async def reconcile_start(
        self, event: AstrMessageEvent, month: str = "",
    ) -> None:
        """创建对账任务。用法: /对账 开始 [YYYY-MM]"""
        user_id = event.get_sender_id()
        month = (month or "").strip()

        # 解析或默认月份
        if month:
            validated = _validate_month(month)
            if validated is None:
                yield event.plain_result(
                    "❌ 月份格式错误，请使用 YYYY-MM 格式，例如 /对账 开始 2026-05"
                )
                return
            month = validated
        else:
            month = _last_month()

        # 检查服务可用
        try:
            if not await self.client.health_check():
                yield event.plain_result(self.fmt.service_unavailable())
                return
        except Exception:
            yield event.plain_result(self.fmt.service_unavailable())
            return

        # 创建任务
        try:
            task = await self.client.create_task(month)
            task_id = task["task_id"]
            self.sessions.create(user_id, task_id, month)
            logger.info(
                "任务已创建 user_id=%s task_id=%s month=%s", user_id, task_id, month
            )
            yield event.plain_result(self.fmt.task_created(task_id, month))
        except FinanceCoreError as e:
            logger.warning("创建任务失败: %s", e.detail)
            yield event.plain_result(self.fmt.api_error(e.status_code, e.detail))

    @reconcile_group.command("状态")
    async def reconcile_status(self, event: AstrMessageEvent) -> None:
        """查询当前对账任务状态。用法: /对账 状态"""
        user_id = event.get_sender_id()
        session = self.sessions.get(user_id)
        if session is None:
            yield event.plain_result(self.fmt.no_active_task())
            return

        # 尝试从服务端刷新状态
        try:
            task = await self.client.get_task_status(session.task_id)
            if task:
                self.sessions.update_status(user_id, task["status"])
                session = self.sessions.get(user_id)
        except FinanceCoreError:
            pass  # 服务不可达时使用本地状态

        yield event.plain_result(self.fmt.task_status(session))

    @reconcile_group.command("余额")
    async def reconcile_balance(self, event: AstrMessageEvent) -> None:
        """提交余额文本。用法: /对账 余额"""
        user_id = event.get_sender_id()
        session = self.sessions.get(user_id)
        if session is None:
            yield event.plain_result(self.fmt.no_active_task())
            return
        if not self.sessions.can_submit_balance(user_id):
            yield event.plain_result(self.fmt.cannot_submit_balance(session))
            return

        # 检查余额文本是否在同一消息中
        balance_text = _extract_balance_after_command(event.message_str)
        if balance_text:
            async for result in self._do_submit_balance(event, balance_text):
                yield result
        else:
            # Two-step flow：标记等待余额文本
            self.sessions.set_awaiting_balance(user_id)
            yield event.plain_result(self.fmt.awaiting_balance_text())

    @reconcile_group.command("执行")
    async def reconcile_execute(self, event: AstrMessageEvent) -> None:
        """触发对账计算。用法: /对账 执行"""
        user_id = event.get_sender_id()
        session = self.sessions.get(user_id)
        if session is None:
            yield event.plain_result(self.fmt.no_active_task())
            return

        if not self.sessions.can_reconcile(user_id):
            missing = self.sessions.missing_roles(user_id)
            if missing:
                yield event.plain_result(self.fmt.missing_files(missing))
            else:
                yield event.plain_result(self.fmt.cannot_reconcile(session))
            return

        # 检查服务可用
        try:
            if not await self.client.health_check():
                yield event.plain_result(self.fmt.service_unavailable())
                return
        except Exception:
            yield event.plain_result(self.fmt.service_unavailable())
            return

        # 触发对账
        try:
            self.sessions.update_status(user_id, "reconciling")
            result = await self.client.trigger_reconcile(session.task_id)
            status = result.get("status", "failed")

            if status == "completed":
                self.sessions.update_status(user_id, "completed")
                summary = result.get("summary") or {}
                logger.info(
                    "对账完成 user_id=%s task_id=%s", user_id, session.task_id
                )
                yield event.plain_result(self.fmt.reconcile_summary(summary))

                # 发送结果文件
                for file_id in ("missing_csv", "report_md"):
                    async for msg in self._send_result_file(
                        event, session.task_id, file_id
                    ):
                        yield msg
            else:
                self.sessions.update_status(user_id, "failed")
                logger.warning(
                    "对账失败 user_id=%s task_id=%s status=%s",
                    user_id, session.task_id, status,
                )
                yield event.plain_result(self.fmt.reconcile_failed())
        except FinanceCoreError as e:
            self.sessions.update_status(user_id, "failed")
            logger.error("对账异常: %s", e.detail)
            yield event.plain_result(self.fmt.api_error(e.status_code, e.detail))

    @reconcile_group.command("取消")
    async def reconcile_cancel(self, event: AstrMessageEvent) -> None:
        """取消当前对账任务。用法: /对账 取消"""
        user_id = event.get_sender_id()
        session = self.sessions.get(user_id)
        if session is None:
            yield event.plain_result(self.fmt.no_active_task())
            return

        task_id = session.task_id
        self.sessions.remove(user_id)
        logger.info("任务已取消 user_id=%s task_id=%s", user_id, task_id)
        yield event.plain_result(self.fmt.task_cancelled(task_id))

    # ── /帮助 命令 ────────────────────────────────────────────────────

    @filter.command("帮助")
    async def show_help(self, event: AstrMessageEvent) -> None:
        """显示使用帮助。用法: /帮助"""
        yield event.plain_result(self.fmt.help_text())

    # ── 事件监听：文件消息 & 余额续接 ──────────────────────────────────

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_message(self, event: AstrMessageEvent) -> None:
        """监听所有消息：
        1. 余额文本续接（two-step flow）
        2. 文件消息自动识别和上传
        """
        user_id = event.get_sender_id()
        message_str = event.message_str.strip() if event.message_str else ""

        # ── 情况 1：余额 two-step 续接 ──────────────────────────────
        if self.sessions.is_awaiting_balance(user_id):
            # 忽略以 / 开头的命令消息
            if message_str and not message_str.startswith("/"):
                self.sessions.clear_awaiting_balance(user_id)
                async for result in self._do_submit_balance(event, message_str):
                    yield result
                return

        # ── 情况 2：文件消息 ────────────────────────────────────────
        file_components = _has_file_component(event.message_obj)
        if file_components:
            for file_comp in file_components:
                async for result in self._handle_file_upload(event, file_comp):
                    yield result
            return

    # ── 内部方法 ──────────────────────────────────────────────────────

    async def _do_submit_balance(
        self, event: AstrMessageEvent, balance_text: str,
    ):
        """提交余额文本到 finance-core。"""
        user_id = event.get_sender_id()
        session = self.sessions.get(user_id)
        if session is None:
            yield event.plain_result(self.fmt.no_active_task())
            return

        try:
            result = await self.client.submit_balance(session.task_id, balance_text)
            self.sessions.set_balance_submitted(user_id)
            logger.info(
                "余额已提交 user_id=%s task_id=%s", user_id, session.task_id,
            )
            yield event.plain_result(
                self.fmt.balance_submitted(
                    result.get("account_count", 0),
                    result.get("liability_count", 0),
                )
            )
        except FinanceCoreError as e:
            logger.warning("余额提交失败: %s", e.detail)
            # 检查是否是解析失败
            if e.status_code == 400 and ("余额" in e.detail or "解析" in e.detail):
                yield event.plain_result(self.fmt.balance_parse_failed())
            else:
                yield event.plain_result(self.fmt.api_error(e.status_code, e.detail))

    async def _handle_file_upload(
        self, event: AstrMessageEvent, file_comp: Any,
    ):
        """处理文件上传：下载 → 上传 finance-core → 更新会话。"""
        user_id = event.get_sender_id()
        session = self.sessions.get(user_id)

        # 无活跃会话 → 自动创建任务
        if session is None:
            local_path, url, filename = _get_file_attrs(file_comp)
            filename = filename or "unknown_file"
            month = _infer_month_from_filename(filename) or _last_month()

            try:
                if not await self.client.health_check():
                    yield event.plain_result(self.fmt.service_unavailable())
                    return
                task = await self.client.create_task(month)
                task_id = task["task_id"]
                self.sessions.create(user_id, task_id, month)
                session = self.sessions.get(user_id)
                logger.info(
                    "自动创建任务（来自文件） user_id=%s task_id=%s month=%s filename=%s",
                    user_id, task_id, month, filename,
                )
            except FinanceCoreError as e:
                yield event.plain_result(self.fmt.api_error(e.status_code, e.detail))
                return

        # 校验状态
        if not self.sessions.can_upload_file(user_id):
            yield event.plain_result(self.fmt.cannot_upload_file(session))
            return

        # 下载文件内容
        content, filename = await self._download_file_content(file_comp)
        if content is None:
            yield event.plain_result(self.fmt.file_download_failed())
            return

        # 上传到 finance-core
        try:
            result = await self.client.upload_file(
                session.task_id, filename, content, role=None,
            )
            role = result["role"]
            row_count = result.get("row_count", 0)
            self.sessions.add_uploaded_role(user_id, role)

            missing = self.sessions.missing_roles(user_id)
            logger.info(
                "文件已上传 user_id=%s task_id=%s role=%s filename=%s row_count=%d",
                user_id, session.task_id, role, filename, row_count,
            )
            yield event.plain_result(
                self.fmt.file_uploaded(role, filename, row_count, missing)
            )
        except FinanceCoreError as e:
            if e.status_code == 409:
                yield event.plain_result(self.fmt.duplicate_file())
            elif e.status_code == 415:
                yield event.plain_result(self.fmt.unrecognized_file_type())
            else:
                yield event.plain_result(self.fmt.api_error(e.status_code, e.detail))

    async def _download_file_content(
        self, file_comp: Any,
    ) -> tuple[bytes | None, str | None]:
        """从 AstrBot File 组件下载文件内容。

        策略：
        1. 如果有本地路径（File.file），直接读取
        2. 如果有 URL（File.url），HTTP 下载
        3. 都没有则返回 None
        """
        local_path, url, filename = _get_file_attrs(file_comp)
        filename = filename or "unknown_file"

        # 优先读取本地文件
        if local_path and os.path.isfile(local_path):
            try:
                with open(local_path, "rb") as f:
                    return f.read(), filename
            except OSError as e:
                logger.error("读取本地文件失败 path=%s error=%s", local_path, e)
                return None, None

        # 其次尝试 URL 下载
        if url:
            try:
                resp = await self.client.client.get(url)
                resp.raise_for_status()
                return resp.content, filename
            except Exception as e:
                logger.error("下载文件 URL 失败 url=%s error=%s", url, e)
                return None, None

        logger.warning("无法获取文件内容: 无本地路径且无 URL")
        return None, None

    async def _send_result_file(
        self, event: AstrMessageEvent, task_id: str, file_id: str,
    ):
        """下载结果文件并通过 QQ 发送。"""
        try:
            result = await self.client.download_result_file(task_id, file_id)
            if result is None:
                yield event.plain_result(self.fmt.result_file_missing(file_id))
                return

            content, _content_type = result

            # 写入临时文件
            suffix = ".csv" if file_id == "missing_csv" else ".md"
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    suffix=suffix, delete=False, prefix="finance_",
                ) as tmp:
                    tmp.write(content)
                    tmp_path = tmp.name

                file_name = self.fmt.result_file_name(file_id, task_id)
                yield event.chain_result([
                    CompFile(file=tmp_path, name=file_name),
                ])
            finally:
                # 清理临时文件（best-effort）
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
        except FinanceCoreError as e:
            yield event.plain_result(self.fmt.api_error(e.status_code, e.detail))
