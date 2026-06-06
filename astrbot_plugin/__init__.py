"""AstrBot 插件：财务核对助手。

通过 QQ 私聊接收账单文件、余额文本，调用 finance-core 服务完成对账，
返回脱敏摘要和结果文件。
"""

# 延迟导入 — 避免在非 AstrBot 环境（如测试）中因缺少 astrobt 依赖而失败
__all__ = ["FinanceReconcilePlugin"]


def __getattr__(name: str):
    if name == "FinanceReconcilePlugin":
        from .main import FinanceReconcilePlugin
        return FinanceReconcilePlugin
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
