from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from finance_core.models import (
    BalanceCheckResult,
    CashflowSummary,
    CreditAccountStats,
    LiabilitySummary,
    MissingTransaction,
    MonthlyAlert,
    OneToOneMatchStats,
    RulesConfig,
    TransactionRecord,
    TransferStats,
    ZeroAmountStats,
)

EXCLUDED_SPECIAL_TYPES = {"退款", "转账", "红包", "提现", "群收款"}


def build_markdown_report(
    month: str,
    processed_at: datetime,
    input_files: list[dict[str, str]],
    qianji_total: int,
    qianji_filtered: int,
    wechat_total: int,
    wechat_filtered: int,
    alipay_total: int,
    alipay_filtered: int,
    qianji_stats: dict,
    wechat_stats: dict,
    alipay_stats: dict,
    match_stats: dict[str, int],
    missing_transactions: list[MissingTransaction],
    special_transactions: list[TransactionRecord],
    output_files: dict[str, str],
    config: RulesConfig | None = None,
    mapping_stats: dict[str, int] | None = None,
    category_stats: dict[str, int] | None = None,
    special_policy_stats: dict[str, int] | None = None,
    weak_match_stats: dict[str, int] | None = None,
    unmatched_reasons: list[dict] | None = None,
    rules_config_label: str = "内置默认规则",
    # ── Spec03: balance & monthly report additions ─────────────────────
    balance_check: BalanceCheckResult | None = None,
    liability_summary: LiabilitySummary | None = None,
    cashflow_summary: CashflowSummary | None = None,
    spending_by_category: list[dict] | None = None,
    alerts: list[MonthlyAlert] | None = None,
    saving_rate: dict | None = None,
    # ── Spec 3.5: credit, transfer & matching additions ───────────────
    credit_account_stats: CreditAccountStats | None = None,
    transfer_stats: TransferStats | None = None,
    zero_amount_stats: ZeroAmountStats | None = None,
    one_to_one_match_stats: OneToOneMatchStats | None = None,
) -> str:
    """Generate the monthly financial report in Markdown."""
    if config is None:
        config = RulesConfig()
    if mapping_stats is None:
        mapping_stats = {}
    if category_stats is None:
        category_stats = {}
    if special_policy_stats is None:
        special_policy_stats = {}
    if weak_match_stats is None:
        weak_match_stats = {}
    if unmatched_reasons is None:
        unmatched_reasons = []
    if spending_by_category is None:
        spending_by_category = []
    if alerts is None:
        alerts = []
    if credit_account_stats is None:
        credit_account_stats = CreditAccountStats()
    if transfer_stats is None:
        transfer_stats = TransferStats()
    if zero_amount_stats is None:
        zero_amount_stats = ZeroAmountStats()
    if one_to_one_match_stats is None:
        one_to_one_match_stats = OneToOneMatchStats()

    lines: list[str] = []

    # ── Title ──────────────────────────────────────────────────────────
    lines.append(f"# {month} 月度财务报告")
    lines.append("")

    # ── 1. 月度总览 ──────────────────────────────────────────────────
    lines.append("## 月度总览")
    lines.append("")
    lines.append(f"- 对账月份：{month}")
    lines.append(f"- 处理时间：{processed_at.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"- 状态：成功")
    lines.append(
        f"- 钱迹流水：{qianji_total} 条（全量）→ {qianji_filtered} 条（目标月份）"
    )
    lines.append(
        f"- 微信流水：{wechat_total} 条（全量）→ {wechat_filtered} 条（目标月份）"
    )
    lines.append(
        f"- 支付宝流水：{alipay_total} 条（全量）→ {alipay_filtered} 条（目标月份）"
    )

    # Cashflow summary in overview
    if cashflow_summary is not None:
        lines.append(f"- 收入合计：{cashflow_summary.income_total:.2f} 元")
        lines.append(f"- 支出合计：{cashflow_summary.expense_total:.2f} 元")
        if cashflow_summary.missing_expense_total > 0:
            lines.append(
                f"- 疑似漏记支出：{cashflow_summary.missing_expense_total:.2f} 元"
            )
        lines.append(f"- 净结余：{cashflow_summary.net_cashflow:.2f} 元")
        if saving_rate is not None and saving_rate.get("available"):
            lines.append(f"- 结余率：{saving_rate['rate']}%")
    else:
        lines.append(f"- 疑似漏记：{len(missing_transactions)} 笔")
        missing_total = sum(
            (m.transaction.amount for m in missing_transactions), Decimal("0")
        )
        lines.append(f"- 疑似漏记总金额：{missing_total:.2f} 元")

    # Balance check status
    if balance_check is not None and balance_check.provided:
        status_labels = {
            "ok": "✓ 一致",
            "warning": "⚠ 存在差异（疑似漏记可解释）",
            "mismatch": "✗ 差异较大，需人工复核",
        }
        lines.append(
            f"- 余额核对：{status_labels.get(balance_check.status, balance_check.status)}"
        )
    else:
        lines.append("- 余额核对：未提供余额")
    lines.append("")

    # ── 2. 余额核对 ──────────────────────────────────────────────────
    lines.append("## 余额核对")
    lines.append("")
    if balance_check is not None and balance_check.provided:
        lines.append(f"- 实际总资产：{balance_check.total_assets:.2f} 元")
        lines.append(f"- 账本估算资产：{balance_check.ledger_assets_estimate:.2f} 元")
        diff = balance_check.difference
        lines.append(f"- 差异：{diff:.2f} 元")
        if balance_check.status == "ok":
            lines.append("- 结论：差异小于等于 1.00 元，余额核对通过。")
        elif balance_check.status == "warning":
            lines.append("- 结论：存在差异，但疑似漏记金额可合理解释，建议补录后再次核对。")
        else:
            lines.append("- 结论：差异较大，无法由疑似漏记金额解释，请人工核对各账户余额。")
    else:
        lines.append("未提供余额输入，无法进行余额核对。")
    lines.append("")

    # ── 3. 负债摘要 ──────────────────────────────────────────────────
    lines.append("## 负债摘要")
    lines.append("")
    if liability_summary is not None and liability_summary.count > 0:
        lines.append(f"- 负债账户数：{liability_summary.count}")
        lines.append(f"- 负债合计：{liability_summary.total_liabilities:.2f} 元")
    elif liability_summary is not None and liability_summary.provided:
        lines.append("无负债账户。")
    else:
        lines.append("未提供余额输入，无法统计负债。")
    lines.append("")

    # ── 3b. Spec 3.5: 信用账户处理摘要 ──────────────────────────────────
    lines.append("## 信用账户处理摘要")
    lines.append("")
    has_credit = (
        credit_account_stats.huabei_expense_confirmed > 0
        or credit_account_stats.delayed_report_only > 0
        or credit_account_stats.manual_source_skipped > 0
        or credit_account_stats.repayment_transfer > 0
    )
    if has_credit:
        lines.append("| 项目 | 笔数 |")
        lines.append("| --- | --- |")
        lines.append(
            f"| 花呗已确认消费 | {credit_account_stats.huabei_expense_confirmed} |"
        )
        lines.append(
            f"| 延期入账/待确认（仅报告） | {credit_account_stats.delayed_report_only} |"
        )
        lines.append(
            f"| 手动来源跳过（白条/月付） | {credit_account_stats.manual_source_skipped} |"
        )
        lines.append(
            f"| 还款转账 | {credit_account_stats.repayment_transfer} |"
        )
    else:
        lines.append("本月无信用账户相关流水。")
    lines.append("")

    # ── 4. 收入支出 ──────────────────────────────────────────────────
    lines.append("## 收入支出")
    lines.append("")
    if cashflow_summary is not None:
        lines.append("| 项目 | 金额 |")
        lines.append("| --- | --- |")
        lines.append(f"| 收入合计 | {cashflow_summary.income_total:.2f} 元 |")
        lines.append(f"| 支出合计（已记） | {cashflow_summary.expense_total:.2f} 元 |")
        lines.append(
            f"| 疑似漏记支出 | {cashflow_summary.missing_expense_total:.2f} 元 |"
        )
        lines.append(f"| 净结余 | {cashflow_summary.net_cashflow:.2f} 元 |")
        if saving_rate is not None and saving_rate.get("available"):
            lines.append(f"| 结余率 | {saving_rate['rate']}% |")
        else:
            lines.append("| 结余率 | 不可计算（收入为 0） |")
    else:
        # Fallback to old-style stats
        lines.append("| 来源 | 支出笔数 | 支出总额 | 收入笔数 | 收入总额 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for label, stats in [
            ("钱迹", qianji_stats),
            ("微信", wechat_stats),
            ("支付宝", alipay_stats),
        ]:
            lines.append(
                f"| {label} "
                f"| {stats['expense_count']} "
                f"| {stats['expense_total']:.2f} "
                f"| {stats['income_count']} "
                f"| {stats['income_total']:.2f} |"
            )
    lines.append("")

    # ── 5. 消费结构 ──────────────────────────────────────────────────
    lines.append("## 消费结构")
    lines.append("")
    if spending_by_category:
        lines.append("| 分类 | 金额 | 笔数 | 占比 |")
        lines.append("| --- | --- | --- | --- |")
        for entry in spending_by_category:
            lines.append(
                f"| {entry['category']} "
                f"| {entry['amount']} "
                f"| {entry['count']} "
                f"| {entry['ratio']}% |"
            )
    else:
        lines.append("无消费分类数据。")
    lines.append("")

    # ── 6. 异常提醒 ──────────────────────────────────────────────────
    lines.append("## 异常提醒")
    lines.append("")
    if alerts:
        for alert in alerts:
            level_icon = "⚠" if alert.level == "warning" else "ℹ"
            lines.append(f"- {level_icon} **{alert.code}**：{alert.message}")
    else:
        lines.append("无异常提醒。")
    lines.append("")

    # ── 7. 疑似漏记流水 ──────────────────────────────────────────────
    lines.append("## 疑似漏记流水")
    lines.append("")
    if missing_transactions:
        lines.append("| 序号 | 来源 | 日期 | 金额 | 建议分类 | 建议账户 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for i, m in enumerate(missing_transactions, 1):
            t = m.transaction
            lines.append(
                f"| {i} "
                f"| {_source_label(t)} "
                f"| {t.transaction_time.strftime('%Y-%m-%d')} "
                f"| {t.amount:.2f} "
                f"| {m.suggested_qianji_category} "
                f"| {m.suggested_account} |"
            )
    else:
        lines.append("无疑似漏记流水。")
    lines.append("")

    # ── 8. 对账明细 ──────────────────────────────────────────────────
    lines.append("## 对账明细")
    lines.append("")

    # 8a. 规则配置
    lines.append("### 规则配置")
    lines.append("")
    lines.append(f"- 规则来源：{rules_config_label}")
    lines.append(f"- 弱匹配模式：{config.weak_match_mode}")
    lines.append(f"- 弱匹配最大日期差：{config.weak_match_max_days} 天")
    lines.append(f"- 弱匹配最小关键词长度：{config.weak_match_min_keyword_length}")
    lines.append(
        f"- 账户映射规则：精确映射 {len(config.exact_accounts)} 条、包含映射 {len(config.contains_accounts)} 条"
    )
    lines.append(f"- 分类建议规则：{len(config.category_rules)} 条")
    lines.append(f"- 特殊流水策略：{len(config.special_flow_policy)} 种类型")
    lines.append("")

    # 8b. 输入文件
    lines.append("### 输入文件")
    lines.append("")
    lines.append("| 角色 | 文件名 | 识别来源 | 状态 |")
    lines.append("| --- | --- | --- | --- |")
    for entry in input_files:
        lines.append(
            f"| {entry['role']} "
            f"| {entry['filename']} "
            f"| {entry['detected']} "
            f"| {entry['status']} |"
        )
    lines.append("")

    # 8c. 匹配规则说明
    lines.append("### 匹配规则说明")
    lines.append("")
    lines.append("| 匹配级别 | 条件 |")
    lines.append("| --- | --- |")
    lines.append("| 强匹配 | 金额一致 + 日期一致 + 收支方向一致 |")
    lines.append("| 中匹配 | 金额一致 + 日期相差 1 天以内 + 收支方向一致 |")
    lines.append(
        f"| 弱匹配 | 金额一致 + 日期相差 {config.weak_match_max_days} 天以内 + 收支方向一致 + 关键词交集 |"
    )
    lines.append("| 未匹配 | 不满足以上任何条件 |")
    lines.append("")

    # 8d. 匹配结果
    lines.append("### 匹配结果")
    lines.append("")
    lines.append("| 匹配级别 | 笔数 | 说明 |")
    lines.append("| --- | --- | --- |")
    lines.append(
        f"| 强匹配 | {match_stats.get('strong', 0)} "
        f"| 金额、日期、收支方向一致 |"
    )
    lines.append(
        f"| 中匹配 | {match_stats.get('medium', 0)} "
        f"| 金额、收支方向一致，日期相差 1 天以内 |"
    )
    weak_count = match_stats.get("weak", 0)
    lines.append(
        f"| 弱匹配 | {weak_count} "
        f"| 金额、收支方向一致，日期相差 ≤ {config.weak_match_max_days} 天，有关键词交集 |"
    )
    lines.append(
        f"| 未匹配 | {match_stats.get('unmatched', 0)} "
        f"| 未找到金额、日期和收支方向匹配的钱迹流水 |"
    )
    lines.append("")

    # 8e. 未匹配原因分布
    if unmatched_reasons:
        lines.append("### 未匹配原因分布")
        lines.append("")
        lines.append("| 原因 | 笔数 |")
        lines.append("| --- | --- |")
        for entry in unmatched_reasons:
            lines.append(f"| {entry['reason']} | {entry['count']} |")
        lines.append("")

    # 8f. 弱匹配候选
    lines.append("### 弱匹配候选")
    lines.append("")
    if weak_match_stats.get("candidates", 0) > 0:
        lines.append(f"- 弱匹配候选数：{weak_match_stats.get('candidates', 0)}")
        lines.append(f"- 已确认为正式匹配：{weak_match_stats.get('confirmed', 0)}")
        if config.weak_match_mode == "suggest_only":
            lines.append(
                "- 当前模式：仅提示（suggest_only），弱匹配候选不阻止疑似漏记生成"
            )
        elif config.weak_match_mode == "confirm":
            lines.append("- 当前模式：确认模式（confirm），弱匹配候选已作为正式匹配")
        else:
            lines.append("- 当前模式：关闭（off），未计算弱匹配候选")
    else:
        lines.append("无弱匹配候选。")
    lines.append("")

    # 8g. 账户映射统计
    lines.append("### 账户映射统计")
    lines.append("")
    if mapping_stats:
        lines.append("| 命中方式 | 笔数 |")
        lines.append("| --- | --- |")
        for key, label in [
            ("exact", "精确映射"),
            ("contains", "包含关键词映射"),
            ("source_default", "来源默认账户"),
            ("fallback_default", "全局默认账户"),
        ]:
            count = mapping_stats.get(key, 0)
            if count > 0:
                lines.append(f"| {label} | {count} |")
    else:
        lines.append("无账户映射数据。")
    lines.append("")

    # 8h. 分类建议统计
    lines.append("### 分类建议统计")
    lines.append("")
    if category_stats:
        lines.append(f"- 命中分类规则：{category_stats.get('matched', 0)} 笔")
        lines.append(
            f"- 未命中（使用「待分类」）：{category_stats.get('fallback_uncategorized', 0)} 笔"
        )
    else:
        lines.append("无分类建议数据。")
    lines.append("")

    # 8i. 特殊流水策略统计
    lines.append("### 特殊流水策略统计")
    lines.append("")
    if special_policy_stats:
        lines.append("| 策略 | 含义 | 笔数 |")
        lines.append("| --- | --- | --- |")
        for key, label in [
            ("exclude_missing", "排除漏记"),
            ("report_only", "仅报告"),
            ("include_expense", "作为手续费支出参与漏记"),
        ]:
            count = special_policy_stats.get(key, 0)
            if count > 0:
                lines.append(
                    f"| {label} | {_policy_description(key)} | {count} |"
                )
    else:
        lines.append("无特殊流水策略统计。")
    lines.append("")

    # 8j. 特殊流水概览
    lines.append("### 特殊流水概览")
    lines.append("")
    if special_transactions:
        lines.append("| 来源 | 日期 | 金额 | 类型 | 特殊标记 | 策略 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for t in special_transactions:
            policy = config.special_flow_policy.get(t.special_type, "report_only")
            lines.append(
                f"| {_source_label(t)} "
                f"| {t.transaction_time.strftime('%Y-%m-%d')} "
                f"| {t.amount:.2f} "
                f"| {t.direction.qianji_label} "
                f"| {t.special_type} "
                f"| {_policy_label(policy)} |"
            )
    else:
        lines.append("无特殊流水。")
    lines.append("")

    # 8k. Spec 3.5: 还款转账与转账候选
    lines.append("### 还款转账与转账候选")
    lines.append("")
    has_transfer = (
        transfer_stats.slash_direction_candidates > 0
        or transfer_stats.repayment_transfers > 0
        or transfer_stats.fee_expenses > 0
    )
    if has_transfer:
        lines.append("| 项目 | 笔数 |")
        lines.append("| --- | --- |")
        lines.append(
            f"| 微信 / 方向转账候选 | {transfer_stats.slash_direction_candidates} |"
        )
        lines.append(
            f"| 还款转账 | {transfer_stats.repayment_transfers} |"
        )
        lines.append(
            f"| 手续费支出 | {transfer_stats.fee_expenses} |"
        )
    else:
        lines.append("本月无转账候选或手续费支出。")
    lines.append("")

    # 8l. Spec 3.5: 0 元流水统计
    lines.append("### 0 元流水统计")
    lines.append("")
    if zero_amount_stats.external_zero_amount > 0:
        lines.append("| 项目 | 笔数 |")
        lines.append("| --- | --- |")
        lines.append(
            f"| 外部 0 元流水 | {zero_amount_stats.external_zero_amount} |"
        )
        lines.append(
            f"| 仅报告（不进入疑似漏记） | {zero_amount_stats.report_only} |"
        )
        if zero_amount_stats.included > 0:
            lines.append(
                f"| 参与正常匹配 | {zero_amount_stats.included} |"
            )
    else:
        lines.append("本月无外部 0 元流水。")
    lines.append("")

    # 8m. Spec 3.5: 一对一匹配统计
    lines.append("### 一对一匹配统计")
    lines.append("")
    if one_to_one_match_stats.matched_external > 0:
        lines.append("| 项目 | 笔数 |")
        lines.append("| --- | --- |")
        lines.append(
            f"| 已匹配外部流水 | {one_to_one_match_stats.matched_external} |"
        )
        lines.append(
            f"| 唯一匹配钱迹流水 | {one_to_one_match_stats.unique_qianji_matched} |"
        )
        if one_to_one_match_stats.duplicate_prevented > 0:
            lines.append(
                f"| 阻止重复匹配 | {one_to_one_match_stats.duplicate_prevented} |"
            )
    else:
        lines.append("本月无外部流水匹配记录。")
    lines.append("")

    # 8n. 输出文件
    lines.append("### 输出文件")
    lines.append("")
    for label, filename in output_files.items():
        lines.append(f"- {label}：`{filename}`")
    lines.append("")

    # ── 9. 已知限制 ──────────────────────────────────────────────────
    lines.append("## 已知限制")
    lines.append("")
    lines.append("- 本阶段只解析用户手动输入的余额和负债，不自动从钱迹、支付宝、微信或白条平台获取余额。")
    lines.append("- 总资产核对是辅助判断，不能替代用户对真实账户余额的人工确认。")
    lines.append("- 负债只做余额呈现和提醒，不解析分期、还款日、利息和账单明细。")
    lines.append("- 消费结构依赖钱迹分类和本地规则建议，可能存在待分类或分类不准确。")
    lines.append("- 月报不接 LLM，因此不生成自然语言 AI 建议，只输出规则统计和基础提醒。")
    lines.append(
        "- 分类建议只做本地关键词规则，不保证一次命中真实钱迹分类体系中的所有分类。"
    )
    lines.append(
        "- 弱匹配默认只作为候选提示，不默认抵消疑似漏记；如用户显式启用 confirm，需重点检查误匹配风险。"
    )
    lines.append(
        "- 账户映射默认值只能提供通用兜底；用户的真实账户名需要在仓库外的本地配置中维护。"
    )
    lines.append("- 本阶段不接入 LLM，报告仅包含规则统计和基础说明。")
    lines.append("- 本阶段不解析 ZIP、加密压缩包、京东白条或美团月付账单。")
    lines.append("- 钱迹专业版的图片、关联账单、记账者、标签等扩展字段本阶段只做兼容和隐私保护，不进入统计模型。")
    lines.append("- 信用账户（花呗、白条、月付）处理依赖关键词匹配，不解析结构化账单或账单周期。")
    lines.append("- 微信 / 方向转账候选需用户人工确认，不自动判断转账目标账户。")
    lines.append("- 白条、月付消费默认以钱迹手动记录为准，不自动从外部账单补录。")
    lines.append("- 花呗延期入账流水（等待确认收货等）仅报告不补录，避免重复记账。")
    lines.append("")

    return "\n".join(lines)


def build_summary_json(
    month: str,
    processed_at: datetime,
    status: str,
    qianji_stats: dict,
    wechat_stats: dict,
    alipay_stats: dict,
    match_stats: dict[str, int],
    missing_count: int,
    missing_total: str,
    special_count: int,
    output_files: dict[str, str],
    rule_stats: dict | None = None,
    mapping_stats: dict[str, int] | None = None,
    category_stats: dict[str, int] | None = None,
    special_policy_stats: dict[str, int] | None = None,
    weak_match_stats: dict[str, int] | None = None,
    # ── Spec03: balance & monthly report additions ─────────────────────
    balance_check_data: dict | None = None,
    liability_summary_data: dict | None = None,
    cashflow_summary_data: dict | None = None,
    spending_by_category_data: list[dict] | None = None,
    saving_rate_data: dict | None = None,
    alerts_data: list[dict] | None = None,
    # ── Spec 3.5: credit, transfer & matching additions ───────────────
    credit_account_stats_data: dict | None = None,
    transfer_stats_data: dict | None = None,
    zero_amount_stats_data: dict | None = None,
    one_to_one_match_stats_data: dict | None = None,
) -> dict:
    """Generate sanitized JSON summary.

    Never includes full counterparty, description, account_name,
    raw bill content, or absolute input file paths.
    """
    if rule_stats is None:
        rule_stats = {}
    if mapping_stats is None:
        mapping_stats = {}
    if category_stats is None:
        category_stats = {}
    if special_policy_stats is None:
        special_policy_stats = {}
    if weak_match_stats is None:
        weak_match_stats = {}

    result: dict = {
        "month": month,
        "processed_at": processed_at.isoformat(),
        "status": status,
        "counts": {
            "qianji": {
                "total": qianji_stats["total"],
                "filtered": qianji_stats["filtered"],
                "expense_count": qianji_stats["expense_count"],
                "expense_total": str(qianji_stats["expense_total"]),
                "income_count": qianji_stats["income_count"],
                "income_total": str(qianji_stats["income_total"]),
            },
            "wechat": {
                "total": wechat_stats["total"],
                "filtered": wechat_stats["filtered"],
                "expense_count": wechat_stats["expense_count"],
                "expense_total": str(wechat_stats["expense_total"]),
                "income_count": wechat_stats["income_count"],
                "income_total": str(wechat_stats["income_total"]),
            },
            "alipay": {
                "total": alipay_stats["total"],
                "filtered": alipay_stats["filtered"],
                "expense_count": alipay_stats["expense_count"],
                "expense_total": str(alipay_stats["expense_total"]),
                "income_count": alipay_stats["income_count"],
                "income_total": str(alipay_stats["income_total"]),
            },
        },
        "match_stats": match_stats,
        "missing": {
            "count": missing_count,
            "total_amount": missing_total,
        },
        "special_count": special_count,
        "output_files": output_files,
        "rule_stats": rule_stats,
        "mapping_stats": mapping_stats,
        "category_stats": category_stats,
        "special_policy_stats": special_policy_stats,
        "weak_match_stats": weak_match_stats,
    }

    # ── Spec03: balance check ──────────────────────────────────────────
    if balance_check_data is not None:
        result["balance_check"] = balance_check_data
    else:
        result["balance_check"] = {
            "provided": False,
            "total_assets": None,
            "ledger_assets_estimate": None,
            "difference": None,
            "status": "not_provided",
        }

    # ── Spec03: liability summary ──────────────────────────────────────
    if liability_summary_data is not None:
        result["liability_summary"] = liability_summary_data
    else:
        result["liability_summary"] = {
            "provided": False,
            "total_liabilities": "0.00",
            "count": 0,
        }

    # ── Spec03: cashflow summary ──────────────────────────────────────
    if cashflow_summary_data is not None:
        result["cashflow_summary"] = cashflow_summary_data
    else:
        result["cashflow_summary"] = {
            "income_total": "0.00",
            "expense_total": "0.00",
            "missing_expense_total": "0.00",
            "net_cashflow": "0.00",
        }

    # ── Spec03: saving rate ───────────────────────────────────────────
    if saving_rate_data is not None:
        result["saving_rate"] = saving_rate_data
    else:
        result["saving_rate"] = {"available": False, "rate": None}

    # ── Spec03: spending by category ──────────────────────────────────
    if spending_by_category_data is not None:
        result["spending_by_category"] = spending_by_category_data
    else:
        result["spending_by_category"] = []

    # ── Spec03: alerts ────────────────────────────────────────────────
    if alerts_data is not None:
        result["alerts"] = alerts_data
    else:
        result["alerts"] = []

    # ── Spec 3.5: credit account stats ────────────────────────────────
    if credit_account_stats_data is not None:
        result["credit_account_stats"] = credit_account_stats_data
    else:
        result["credit_account_stats"] = {
            "huabei_expense_confirmed": 0,
            "delayed_report_only": 0,
            "manual_source_skipped": 0,
            "repayment_transfer": 0,
        }

    # ── Spec 3.5: transfer stats ──────────────────────────────────────
    if transfer_stats_data is not None:
        result["transfer_stats"] = transfer_stats_data
    else:
        result["transfer_stats"] = {
            "slash_direction_candidates": 0,
            "repayment_transfers": 0,
            "fee_expenses": 0,
        }

    # ── Spec 3.5: zero amount stats ───────────────────────────────────
    if zero_amount_stats_data is not None:
        result["zero_amount_stats"] = zero_amount_stats_data
    else:
        result["zero_amount_stats"] = {
            "external_zero_amount": 0,
            "report_only": 0,
            "included": 0,
        }

    # ── Spec 3.5: one-to-one match stats ──────────────────────────────
    if one_to_one_match_stats_data is not None:
        result["one_to_one_match_stats"] = one_to_one_match_stats_data
    else:
        result["one_to_one_match_stats"] = {
            "matched_external": 0,
            "unique_qianji_matched": 0,
            "duplicate_prevented": 0,
        }

    return result


def _source_label(transaction: TransactionRecord) -> str:
    source = transaction.source.value
    if source.startswith("qianji"):
        return "钱迹"
    if source == "wechat":
        return "微信"
    if source == "alipay":
        return "支付宝"
    return source


def _policy_label(policy: str) -> str:
    labels = {
        "exclude_missing": "排除漏记",
        "report_only": "仅报告",
        "include_expense": "纳入支出",
    }
    return labels.get(policy, policy)


def _policy_description(policy: str) -> str:
    descriptions = {
        "exclude_missing": "不进入疑似漏记 CSV",
        "report_only": "仅在报告中展示",
        "include_expense": "若为支出且未匹配则进入疑似漏记",
    }
    return descriptions.get(policy, policy)
