"""QQ 消息格式化模块。

所有方法均为纯函数，输入数据 → 输出字符串。
输出严格遵守脱敏规则：不包含商户名、备注、账户名、余额原文、文件路径等敏感信息。
"""

from __future__ import annotations

from typing import Any

# ── 角色名中文映射 ──────────────────────────────────────────────────────

ROLE_NAMES: dict[str, str] = {
    "qianji_export": "钱迹导出",
    "wechat": "微信",
    "alipay": "支付宝",
    "qianji_import_template": "钱迹导入模板",
}


def _role_label(role: str) -> str:
    """将英文角色名转为中文显示名。"""
    return ROLE_NAMES.get(role, role)


def _sorted_role_labels(roles: set[str]) -> list[str]:
    """将角色集合转为排序后的中文标签列表。"""
    return [_role_label(r) for r in sorted(roles)]


# ── MessageFormatter ────────────────────────────────────────────────────


class MessageFormatter:
    """生成所有面向 QQ 用户的消息文本。

    每条消息都是纯文本字符串，可直接通过 event.plain_result() 发送。
    所有金额、统计数字使用服务端返回的值，本模块不做数值处理。
    """

    # ── 帮助 ───────────────────────────────────────────────────────────

    @staticmethod
    def help_text() -> str:
        """返回完整使用说明。"""
        return (
            "📋 财务核对助手使用说明\n"
            "\n"
            "命令列表：\n"
            "/对账 开始 [YYYY-MM]  — 创建对账任务（不指定月份默认为上月）\n"
            "/对账 状态             — 查询当前任务状态\n"
            "/对账 余额             — 提交余额文本\n"
            "/对账 执行             — 触发对账计算\n"
            "/对账 取消             — 取消当前任务\n"
            "/帮助                  — 显示本帮助\n"
            "\n"
            "直接发送文件即可上传账单（无需命令前缀）：\n"
            "  · 钱迹导出 CSV\n"
            "  · 微信账单 XLSX\n"
            "  · 支付宝账单 CSV\n"
            "  · 钱迹导入模板 CSV\n"
            "\n"
            "余额文本格式示例：\n"
            "本月实际余额：\n"
            "总资产：12800.50\n"
            "微信余额：230.00\n"
            "支付宝余额：500.00\n"
            "花呗：-1200.00"
        )

    # ── 任务相关 ───────────────────────────────────────────────────────

    @staticmethod
    def task_created(task_id: str, month: str) -> str:
        """任务创建成功的确认消息。"""
        return (
            f"✅ 对账任务已创建\n"
            f"任务 ID：{task_id}\n"
            f"月份：{month}\n"
            f"\n"
            f"请上传账单文件（钱迹导出、微信、支付宝、钱迹导入模板）。"
        )

    @staticmethod
    def task_status(session: Any) -> str:
        """格式化会话状态信息。"""
        from .session_manager import UserSession

        s: UserSession = session
        status_names: dict[str, str] = {
            "idle": "空闲",
            "created": "已创建",
            "files_uploaded": "文件已上传",
            "reconciling": "对账中",
            "completed": "已完成",
            "failed": "失败",
        }
        status_cn = status_names.get(s.status, s.status)

        lines = [
            f"📋 任务状态",
            f"任务 ID：{s.task_id}",
            f"月份：{s.month}",
            f"状态：{status_cn}",
        ]

        if s.uploaded_roles:
            uploaded = "、".join(_sorted_role_labels(s.uploaded_roles))
            lines.append(f"已上传：{uploaded}")

        if s.balance_submitted:
            lines.append("余额：已提交")
        else:
            lines.append("余额：未提交")

        return "\n".join(lines)

    @staticmethod
    def task_cancelled(task_id: str) -> str:
        """任务取消确认消息。"""
        return f"✅ 任务 {task_id} 已取消。可随时使用 /对账 开始 创建新任务。"

    @staticmethod
    def no_active_task() -> str:
        """无活跃任务时的提示。"""
        return "❌ 暂无活跃对账任务。请使用 /对账 开始 [YYYY-MM] 创建任务。"

    # ── 服务状态 ───────────────────────────────────────────────────────

    @staticmethod
    def service_unavailable() -> str:
        """finance-core 服务不可用时的提示。"""
        return "❌ 对账服务暂时不可用，请稍后重试。"

    # ── 文件上传 ───────────────────────────────────────────────────────

    @staticmethod
    def file_uploaded(
        role: str, filename: str, row_count: int, missing_roles: set[str],
    ) -> str:
        """文件上传成功的确认消息。

        Args:
            role: 识别到的文件角色（英文 key）
            filename: 原始文件名
            row_count: 解析出的数据行数
            missing_roles: 还缺失的文件角色集合
        """
        role_name = _role_label(role)
        msg = f"✅ 已接收 {role_name} 账单（{row_count} 行）"

        if missing_roles:
            missing_names = _sorted_role_labels(missing_roles)
            msg += f"\n还需上传：{'、'.join(missing_names)}"
        else:
            msg += "\n所有文件已齐备，可使用 /对账 执行 触发对账。"

        return msg

    @staticmethod
    def duplicate_file() -> str:
        """文件重复上传的提示。"""
        return "❌ 该类型文件已上传，如需重新上传请先取消当前任务（/对账 取消）。"

    @staticmethod
    def unrecognized_file_type() -> str:
        """文件类型无法识别的提示。"""
        return "❌ 无法识别文件类型，请确认发送的是钱迹导出、微信或支付宝账单。"

    @staticmethod
    def file_download_failed() -> str:
        """文件下载失败的提示。"""
        return "❌ 文件获取失败，请重试。如果文件较大，请稍等后重新发送。"

    # ── 余额 ───────────────────────────────────────────────────────────

    @staticmethod
    def awaiting_balance_text() -> str:
        """提示用户输入余额文本（two-step flow）。"""
        return (
            "请在下一行或下一条消息发送余额文本。\n"
            "\n"
            "格式示例：\n"
            "本月实际余额：\n"
            "总资产：12800.50\n"
            "微信余额：230.00\n"
            "支付宝余额：500.00\n"
            "花呗：-1200.00"
        )

    @staticmethod
    def balance_submitted(account_count: int, liability_count: int) -> str:
        """余额提交成功的确认消息。"""
        return f"✅ 已提交余额（{account_count} 个资产账户，{liability_count} 个负债账户）"

    @staticmethod
    def balance_parse_failed() -> str:
        """余额解析失败的提示。"""
        return (
            "❌ 余额解析失败，请检查格式。\n"
            "\n"
            "正确格式示例：\n"
            "本月实际余额：\n"
            "总资产：12800.50\n"
            "微信余额：230.00\n"
            "支付宝余额：500.00\n"
            "花呗：-1200.00"
        )

    # ── 对账 ───────────────────────────────────────────────────────────

    @staticmethod
    def missing_files(missing_roles: set[str]) -> str:
        """缺少必要文件的提示。"""
        missing_names = _sorted_role_labels(missing_roles)
        return f"❌ 还缺少以下文件：{'、'.join(missing_names)}，请先上传。"

    @staticmethod
    def reconcile_summary(summary: dict[str, Any]) -> str:
        """格式化对账摘要。

        根据 spec 5.9 的格式：
        - 月份、流水统计、匹配统计、漏记统计
        - 余额核对（如果有）
        - 不包含任何敏感原文（商户名、账户名、余额具体数值等）
        """
        month = summary.get("month", "未知")
        qianji = summary.get("qianji_filtered", 0)
        wechat = summary.get("wechat_filtered", 0)
        alipay = summary.get("alipay_filtered", 0)
        strong = summary.get("match_strong", 0)
        medium = summary.get("match_medium", 0)
        weak = summary.get("match_weak", 0)
        unmatched = summary.get("match_unmatched", 0)
        missing_count = summary.get("missing_count", 0)
        missing_total_raw = summary.get("missing_total", 0)
        # missing_total 可能是字符串（API 返回）或数字
        if isinstance(missing_total_raw, str):
            try:
                missing_total_val = float(missing_total_raw)
            except (ValueError, TypeError):
                missing_total_val = 0.0
        else:
            missing_total_val = float(missing_total_raw)
        processing_time = summary.get("processing_time_seconds", 0)

        lines = [
            f"📊 {month} 月对账完成",
            "",
            f"钱迹流水：{qianji} 条",
            f"微信流水：{wechat} 条",
            f"支付宝流水：{alipay} 条",
            "",
            f"强匹配：{strong} 条 | 中匹配：{medium} 条",
            f"弱匹配：{weak} 条 | 未匹配：{unmatched} 条",
            "",
            f"疑似漏记：{missing_count} 笔，总金额 ¥{missing_total_val:,.2f}",
        ]

        # 余额核对（如果有）
        balance = summary.get("balance_check")
        if balance and isinstance(balance, dict):
            status = balance.get("status", "未知")
            total_assets = balance.get("total_assets", 0)
            ledger_estimate = balance.get("ledger_estimate", 0)
            difference = balance.get("difference", 0)
            lines.extend([
                "",
                f"💰 余额核对：{status}",
                f"总资产核对：¥{total_assets:,.2f}（账面 ¥{ledger_estimate:,.2f}，差异 ¥{difference:,.2f}）",
            ])

        lines.extend([
            "",
            f"⏱ 处理耗时：{processing_time:.1f} 秒",
            "",
            "已发送钱迹导入 CSV 和月度报告，请查收。",
        ])

        return "\n".join(lines)

    @staticmethod
    def reconcile_failed() -> str:
        """对账失败的提示。"""
        return "❌ 对账处理失败，请稍后重试。如多次失败，请联系管理员。"

    @staticmethod
    def cannot_reconcile(session: Any) -> str:
        """当前状态不允许对账的提示。"""
        from .session_manager import UserSession
        s: UserSession = session
        if s.status not in ("files_uploaded",):
            return f"❌ 当前状态（{s.status}）不允许对账。请先上传所有必要文件。"
        missing = s.missing_roles()
        if missing:
            missing_names = _sorted_role_labels(missing)
            return f"❌ 还缺少以下文件：{'、'.join(missing_names)}，请先上传。"
        return "❌ 当前状态不允许对账。"

    # ── 状态检查 ───────────────────────────────────────────────────────

    @staticmethod
    def cannot_submit_balance(session: Any) -> str:
        """不允许提交余额的提示。"""
        from .session_manager import UserSession
        s: UserSession = session
        if s.balance_submitted:
            return "❌ 余额已提交，无需重复提交。"
        return f"❌ 当前状态不允许提交余额。请先创建任务并上传文件。"

    @staticmethod
    def cannot_upload_file(session: Any) -> str:
        """不允许上传文件的提示。"""
        from .session_manager import UserSession
        s: UserSession = session
        return "❌ 当前状态不允许上传文件。请先创建任务（/对账 开始）。"

    # ── 结果文件 ───────────────────────────────────────────────────────

    @staticmethod
    def result_file_missing(file_id: str) -> str:
        """结果文件缺失的提示。"""
        name = {"missing_csv": "漏记 CSV", "report_md": "月度报告"}.get(
            file_id, file_id
        )
        return f"⚠️ {name} 文件生成失败，请稍后重试。"

    @staticmethod
    def result_file_name(file_id: str, task_id: str) -> str:
        """生成结果文件的展示名称。"""
        month_part = task_id[4:10] if len(task_id) >= 10 else task_id
        if file_id == "missing_csv":
            return f"漏记导入_{month_part}.csv"
        elif file_id == "report_md":
            return f"月度报告_{month_part}.md"
        elif file_id == "summary_json":
            return f"对账摘要_{month_part}.json"
        return f"{file_id}_{month_part}"

    # ── 错误消息 ───────────────────────────────────────────────────────

    @staticmethod
    def api_error(status_code: int | None = None, detail: str = "") -> str:
        """根据 HTTP 状态码返回用户友好的错误消息。

        绝不暴露原始 error.detail，只返回通用的、脱敏后的中文提示。
        """
        if status_code == 404:
            return "❌ 任务不存在或已过期。请使用 /对账 开始 创建新任务。"
        if status_code == 409:
            return "❌ 该类型文件已上传，如需重新上传请先取消当前任务。"
        if status_code == 415:
            return "❌ 无法识别文件类型，请确认发送的是钱迹导出、微信或支付宝账单。"
        if status_code == 422:
            return "❌ 请求数据格式有误，请检查输入。"
        if status_code is not None and status_code >= 500:
            return "❌ 对账处理失败，请稍后重试或联系管理员。"
        if status_code is None:
            return "❌ 对账服务暂时不可用，请稍后重试。"
        return "❌ 操作失败，请稍后重试。"
