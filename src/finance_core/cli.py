from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from finance_core.balances import (
    build_balance_check,
    build_cashflow_summary,
    build_liability_summary,
    build_monthly_alerts,
    build_saving_rate,
    build_spending_by_category,
    load_balance_input,
)
from finance_core.config import load_rules_config
from finance_core.exporters import export_qianji_import_csv, read_qianji_import_template
from finance_core.matching import find_missing_transactions, reconcile_transactions
from finance_core.models import (
    CreditAccountStats,
    Direction,
    MatchLevel,
    MatchResult,
    OneToOneMatchStats,
    RulesConfig,
    SourceType,
    TransactionRecord,
    TransactionTreatment,
    TransferStats,
    ZeroAmountStats,
)
from finance_core.parsers import detect_source, parse_bill_file
from finance_core.periods import filter_transactions_by_month, parse_month
from finance_core.reports import build_markdown_report, build_summary_json
from finance_core.rules import (
    map_account,
    resolve_special_policy,
    suggest_category,
)
from finance_core.transaction_rules import classify_transaction_treatment


def run_reconcile_cli(argv: list[str]) -> int:
    """Entry point callable from tests — returns an exit code."""
    try:
        args = _parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if exc.code is not None else 2

    # ── 0. Validate balance input mutual exclusion ───────────────────
    if args.balance_text is not None and args.balance_file is not None:
        print("参数错误：--balance-text 和 --balance-file 不能同时传入", file=sys.stderr)
        return 2

    # ── 0b. Load balance input ───────────────────────────────────────
    try:
        balance_snapshot = load_balance_input(
            balance_text=args.balance_text,
            balance_file=args.balance_file,
        )
    except ValueError as e:
        print(f"参数错误：{e}", file=sys.stderr)
        return 2

    # ── 1. Validate month ────────────────────────────────────────────
    try:
        parse_month(args.month)
    except ValueError as e:
        print(f"参数错误：{e}", file=sys.stderr)
        return 2

    # ── 1b. Load rules config ────────────────────────────────────────
    try:
        config = load_rules_config(args.rules_config)
    except FileNotFoundError as e:
        print(f"参数错误：{e}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"参数错误：{e}", file=sys.stderr)
        return 2

    # ── 2. Validate input files exist & source type matches role ────
    _ROLE_SOURCE_MAP = {
        "钱迹导出账单": (args.qianji_export, SourceType.QIANJI_EXPORT),
        "微信账单": (args.wechat_bill, SourceType.WECHAT),
        "支付宝账单": (args.alipay_bill, SourceType.ALIPAY),
        "钱迹导入模板": (args.qianji_template, SourceType.QIANJI_IMPORT_TEMPLATE),
    }

    input_file_details: list[dict[str, str]] = []
    for role, (path_str, expected_source) in _ROLE_SOURCE_MAP.items():
        p = Path(path_str)
        if not p.exists():
            print(f"参数错误：{role}文件不存在", file=sys.stderr)
            return 2
        if not p.is_file():
            print(f"参数错误：{role}路径不是文件", file=sys.stderr)
            return 2

        # 检测实际来源类型
        try:
            detected = detect_source(path_str)
        except Exception:
            print(
                f"文件识别失败：{role}无法识别文件格式", file=sys.stderr
            )
            return 3

        if detected is not expected_source:
            _expected_label = _source_type_label(expected_source)
            _detected_label = _source_type_label(detected)
            print(
                f"文件识别失败：{role}期望 {_expected_label}，"
                f"但检测到 {_detected_label}，请检查输入文件是否正确",
                file=sys.stderr,
            )
            return 3

        input_file_details.append(
            {
                "role": role,
                "filename": p.name,
                "detected": _source_type_label(detected),
                "status": "✓",
            }
        )

    # ── 3. Validate / create output directory ──────────────────────
    output_dir = Path(args.output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"参数错误：无法创建输出目录 — {exc}", file=sys.stderr)
        return 2
    # 输出目录可写性检查
    test_file = output_dir / ".write_test"
    try:
        test_file.touch()
        test_file.unlink()
    except OSError:
        print(f"参数错误：输出目录不可写", file=sys.stderr)
        return 2

    # ── 4. Parse bill files ────────────────────────────────────────
    # 钱迹导出账单
    try:
        qianji_all = parse_bill_file(args.qianji_export)
    except Exception as exc:
        print(f"文件解析失败：钱迹账单解析失败", file=sys.stderr)
        return 3

    # 微信账单
    try:
        wechat_all = parse_bill_file(args.wechat_bill)
    except Exception as exc:
        print(f"文件解析失败：微信账单解析失败", file=sys.stderr)
        return 3

    # 支付宝账单
    try:
        alipay_all = parse_bill_file(args.alipay_bill)
    except Exception as exc:
        print(f"文件解析失败：支付宝账单解析失败", file=sys.stderr)
        return 3

    # 钱迹导入模板
    try:
        template = read_qianji_import_template(args.qianji_template)
    except Exception as exc:
        print(f"文件解析失败：钱迹导入模板读取失败", file=sys.stderr)
        return 3

    # ── 5. Filter by month ─────────────────────────────────────────
    qianji_filtered = filter_transactions_by_month(qianji_all, args.month)
    wechat_filtered = filter_transactions_by_month(wechat_all, args.month)
    alipay_filtered = filter_transactions_by_month(alipay_all, args.month)

    # ── 6. Reconcile ───────────────────────────────────────────────
    external_all = wechat_filtered + alipay_filtered
    try:
        matches = reconcile_transactions(qianji_filtered, external_all, config)
        missing = find_missing_transactions(qianji_filtered, external_all, config)
    except Exception as exc:
        print(f"对账失败：匹配过程异常", file=sys.stderr)
        return 4

    # ── 7. Compute statistics ─────────────────────────────────────
    qianji_stats = _compute_stats(qianji_all, qianji_filtered)
    wechat_stats = _compute_stats(wechat_all, wechat_filtered)
    alipay_stats = _compute_stats(alipay_all, alipay_filtered)

    match_stats = {
        "strong": sum(1 for m in matches if m.level is MatchLevel.STRONG),
        "medium": sum(1 for m in matches if m.level is MatchLevel.MEDIUM),
        "weak": sum(1 for m in matches if m.level is MatchLevel.WEAK),
        "unmatched": sum(1 for m in matches if m.level is MatchLevel.UNMATCHED),
    }

    # 特殊流水及策略统计
    special_transactions, special_policy_stats = _collect_special_with_policy(
        qianji_filtered, wechat_filtered, alipay_filtered, config
    )

    # 账户映射统计
    mapping_stats = _compute_mapping_stats(missing, config)

    # 分类建议统计
    category_stats = _compute_category_stats(missing)

    # 弱匹配候选统计
    weak_match_stats = _compute_weak_match_stats(matches, config)

    # 未匹配原因分布
    unmatched_reasons = _compute_unmatched_reasons(matches)

    missing_total = str(
        sum((m.transaction.amount for m in missing), Decimal("0.00"))
    )

    # ── 7b. Spec03: Balance & monthly report computations ──────────
    balance_check = build_balance_check(balance_snapshot, qianji_filtered, missing)
    liability_summary = build_liability_summary(balance_snapshot)
    cashflow_summary = build_cashflow_summary(qianji_filtered, missing)
    saving_rate = build_saving_rate(cashflow_summary)
    spending_by_category = build_spending_by_category(qianji_filtered, missing)
    alerts = build_monthly_alerts(
        balance_check=balance_check,
        liability_summary=liability_summary,
        cashflow=cashflow_summary,
        qianji_transactions=qianji_filtered,
        missing_transactions=missing,
        spending_by_category=spending_by_category,
    )

    # ── 7c. Spec 3.5: Credit, transfer & one-to-one match stats ──────
    credit_stats, transfer_st, zero_st, o2o_stats = _compute_spec35_stats(
        external_all, matches, config
    )

    # ── 8. Generate output files ──────────────────────────────────
    month_str = args.month  # already validated as YYYY-MM
    output_files = {
        "疑似漏记导入文件": f"missing-qianji-import-{month_str}.csv",
        "月度财务报告": f"reconcile-report-{month_str}.md",
        "机器可读摘要": f"summary-{month_str}.json",
    }

    processed_at = datetime.now().replace(microsecond=0)

    # 8a. Missing CSV
    try:
        csv_content = export_qianji_import_csv(args.qianji_template, missing)
        csv_path = output_dir / output_files["疑似漏记导入文件"]
        csv_path.write_text(csv_content + "\n", encoding="utf-8-sig")
    except Exception as exc:
        print(f"对账失败：疑似漏记 CSV 导出失败", file=sys.stderr)
        return 4

    # 8b. Markdown report
    try:
        rules_config_label = (
            "自定义配置文件" if args.rules_config is not None else "内置默认规则"
        )
        report = build_markdown_report(
            month=month_str,
            processed_at=processed_at,
            input_files=input_file_details,
            qianji_total=qianji_stats["total"],
            qianji_filtered=qianji_stats["filtered"],
            wechat_total=wechat_stats["total"],
            wechat_filtered=wechat_stats["filtered"],
            alipay_total=alipay_stats["total"],
            alipay_filtered=alipay_stats["filtered"],
            qianji_stats=qianji_stats,
            wechat_stats=wechat_stats,
            alipay_stats=alipay_stats,
            match_stats=match_stats,
            missing_transactions=missing,
            special_transactions=special_transactions,
            output_files=output_files,
            config=config,
            mapping_stats=mapping_stats,
            category_stats=category_stats,
            special_policy_stats=special_policy_stats,
            weak_match_stats=weak_match_stats,
            unmatched_reasons=unmatched_reasons,
            rules_config_label=rules_config_label,
            balance_check=balance_check,
            liability_summary=liability_summary,
            cashflow_summary=cashflow_summary,
            spending_by_category=spending_by_category,
            alerts=alerts,
            saving_rate=saving_rate,
            credit_account_stats=credit_stats,
            transfer_stats=transfer_st,
            zero_amount_stats=zero_st,
            one_to_one_match_stats=o2o_stats,
        )
        report_path = output_dir / output_files["月度财务报告"]
        report_path.write_text(report, encoding="utf-8")
    except Exception as exc:
        print(f"对账失败：Markdown 报告生成失败", file=sys.stderr)
        return 4

    # 8c. JSON summary
    try:
        rule_stats = {
            "rules_config": rules_config_label,
            "weak_match_mode": config.weak_match_mode,
        }

        # Build spec03 JSON data (sanitized — no account names, no raw text)
        balance_check_data = {
            "provided": balance_check.provided,
            "total_assets": str(balance_check.total_assets)
            if balance_check.total_assets is not None
            else None,
            "ledger_assets_estimate": str(balance_check.ledger_assets_estimate)
            if balance_check.ledger_assets_estimate is not None
            else None,
            "difference": str(balance_check.difference)
            if balance_check.difference is not None
            else None,
            "status": balance_check.status,
        }

        liability_data = {
            "provided": liability_summary.provided,
            "total_liabilities": str(liability_summary.total_liabilities),
            "count": liability_summary.count,
        }

        cashflow_data = {
            "income_total": str(cashflow_summary.income_total),
            "expense_total": str(cashflow_summary.expense_total),
            "missing_expense_total": str(cashflow_summary.missing_expense_total),
            "net_cashflow": str(cashflow_summary.net_cashflow),
        }

        alerts_data = [
            {
                "level": a.level,
                "code": a.code,
                "message": a.message,
            }
            for a in alerts
        ]

        summary = build_summary_json(
            month=month_str,
            processed_at=processed_at,
            status="success",
            qianji_stats=qianji_stats,
            wechat_stats=wechat_stats,
            alipay_stats=alipay_stats,
            match_stats=match_stats,
            missing_count=len(missing),
            missing_total=missing_total,
            special_count=len(special_transactions),
            output_files=output_files,
            rule_stats=rule_stats,
            mapping_stats=mapping_stats,
            category_stats=category_stats,
            special_policy_stats=special_policy_stats,
            weak_match_stats=weak_match_stats,
            balance_check_data=balance_check_data,
            liability_summary_data=liability_data,
            cashflow_summary_data=cashflow_data,
            spending_by_category_data=spending_by_category,
            saving_rate_data=saving_rate,
            alerts_data=alerts_data,
            credit_account_stats_data={
                "huabei_expense_confirmed": credit_stats.huabei_expense_confirmed,
                "delayed_report_only": credit_stats.delayed_report_only,
                "manual_source_skipped": credit_stats.manual_source_skipped,
                "repayment_transfer": credit_stats.repayment_transfer,
            },
            transfer_stats_data={
                "slash_direction_candidates": transfer_st.slash_direction_candidates,
                "repayment_transfers": transfer_st.repayment_transfers,
                "fee_expenses": transfer_st.fee_expenses,
            },
            zero_amount_stats_data={
                "external_zero_amount": zero_st.external_zero_amount,
                "report_only": zero_st.report_only,
                "included": zero_st.included,
            },
            one_to_one_match_stats_data={
                "matched_external": o2o_stats.matched_external,
                "unique_qianji_matched": o2o_stats.unique_qianji_matched,
                "duplicate_prevented": o2o_stats.duplicate_prevented,
            },
        )
        summary_path = output_dir / output_files["机器可读摘要"]
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:
        print(f"对账失败：JSON 摘要生成失败", file=sys.stderr)
        return 4

    # ── 9. Privacy check ──────────────────────────────────────────
    for output_path in [csv_path, report_path, summary_path]:
        if _contains_sensitive_content(output_path):
            print(
                f"隐私保护失败：输出文件可能包含敏感原文",
                file=sys.stderr,
            )
            return 5

    # ── 10. Terminal summary ──────────────────────────────────────
    rules_label = "自定义" if args.rules_config else "内置默认"
    print(f"对账月份：{month_str}")
    print(f"规则配置：{rules_label}")
    print(f"输入来源：钱迹、微信、支付宝")
    print(
        f"钱迹流水：{qianji_stats['total']} 条（全量）→ {qianji_stats['filtered']} 条（目标月份）"
    )
    print(
        f"微信流水：{wechat_stats['total']} 条（全量）→ {wechat_stats['filtered']} 条（目标月份）"
    )
    print(
        f"支付宝流水：{alipay_stats['total']} 条（全量）→ {alipay_stats['filtered']} 条（目标月份）"
    )
    print(
        f"匹配结果：强匹配 {match_stats['strong']}、中匹配 {match_stats['medium']}、"
        f"弱匹配 {match_stats['weak']}、未匹配 {match_stats['unmatched']}"
    )
    if weak_match_stats.get("candidates", 0) > 0:
        print(f"弱匹配候选：{weak_match_stats['candidates']} 个")
    if mapping_stats:
        print(
            f"账户映射：精确 {mapping_stats.get('exact', 0)}、"
            f"包含 {mapping_stats.get('contains', 0)}、"
            f"来源默认 {mapping_stats.get('source_default', 0)}、"
            f"兜底 {mapping_stats.get('fallback_default', 0)}"
        )
    print(f"疑似漏记：{len(missing)} 笔，合计 {missing_total} 元")

    # ── Spec 3.5: credit, transfer & one-to-one stats (no raw data) ──
    if credit_stats.huabei_expense_confirmed > 0:
        print(f"花呗已确认消费：{credit_stats.huabei_expense_confirmed} 笔")
    if credit_stats.delayed_report_only > 0:
        print(f"延期入账/待确认（仅报告）：{credit_stats.delayed_report_only} 笔")
    if credit_stats.manual_source_skipped > 0:
        print(f"手动来源跳过（白条/月付）：{credit_stats.manual_source_skipped} 笔")
    if credit_stats.repayment_transfer > 0:
        print(f"还款转账：{credit_stats.repayment_transfer} 笔（不进入消费结构）")
    if transfer_st.slash_direction_candidates > 0:
        print(f"转账候选（微信 / 方向）：{transfer_st.slash_direction_candidates} 笔")
    if transfer_st.fee_expenses > 0:
        print(f"手续费支出：{transfer_st.fee_expenses} 笔")
    if zero_st.external_zero_amount > 0:
        print(f"0 元流水：{zero_st.external_zero_amount} 笔（仅报告）")
    if o2o_stats.duplicate_prevented > 0:
        print(
            f"一对一匹配：阻止 {o2o_stats.duplicate_prevented} 次重复匹配"
        )

    # ── Spec03: balance status in terminal (no account names) ──────
    if balance_check.provided:
        status_labels = {
            "ok": "一致",
            "warning": "存在差异",
            "mismatch": "差异较大",
        }
        print(
            f"余额核对：{status_labels.get(balance_check.status, balance_check.status)} "
            f"（差异 {balance_check.difference:.2f} 元）"
        )
        if liability_summary.total_liabilities > 0:
            print(f"负债合计：{liability_summary.total_liabilities:.2f} 元")
        if saving_rate.get("available"):
            print(f"结余率：{saving_rate['rate']}%")
        print(f"异常提醒：{len(alerts)} 条")
    else:
        print("余额核对：未提供")

    print(
        f"输出文件：{output_files['疑似漏记导入文件']}、"
        f"{output_files['月度财务报告']}、"
        f"{output_files['机器可读摘要']}"
    )

    return 0


# ── Spec 3.5 helpers ──────────────────────────────────────────────────────


def _compute_spec35_stats(
    external_all: list[TransactionRecord],
    matches: list[MatchResult],
    config: RulesConfig,
) -> tuple[CreditAccountStats, TransferStats, ZeroAmountStats, OneToOneMatchStats]:
    """Compute Spec 3.5 statistics from external transactions and matches."""
    credit = CreditAccountStats()
    transfer = TransferStats()
    zero = ZeroAmountStats()

    # Track used qianji IDs from matches
    used_qianji_ids: set[int] = set()
    for m in matches:
        if m.qianji is not None and m.level in (
            MatchLevel.STRONG,
            MatchLevel.MEDIUM,
            MatchLevel.WEAK,
        ):
            used_qianji_ids.add(id(m.qianji))

    # One-to-one stats
    o2o_matched_external = sum(
        1 for m in matches
        if m.level in (MatchLevel.STRONG, MatchLevel.MEDIUM, MatchLevel.WEAK)
    )
    duplicate_prevented = sum(
        1 for m in matches
        if m.level is MatchLevel.UNMATCHED and "已被其他外部流水占用" in m.reason
    )
    o2o = OneToOneMatchStats(
        matched_external=o2o_matched_external,
        unique_qianji_matched=len(used_qianji_ids),
        duplicate_prevented=duplicate_prevented,
    )

    # Classify each external transaction
    for txn in external_all:
        treatment = classify_transaction_treatment(txn, config, is_external=True)

        if treatment.treatment_type == "normal_expense":
            # Check if it's a huabei confirmed expense
            huabei_account = config.credit_accounts["accounts"].get("huabei", "花呗")
            if treatment.suggested_account == huabei_account:
                credit = CreditAccountStats(
                    huabei_expense_confirmed=credit.huabei_expense_confirmed + 1,
                    delayed_report_only=credit.delayed_report_only,
                    manual_source_skipped=credit.manual_source_skipped,
                    repayment_transfer=credit.repayment_transfer,
                )

        elif treatment.treatment_type == "delayed_credit":
            credit = CreditAccountStats(
                huabei_expense_confirmed=credit.huabei_expense_confirmed,
                delayed_report_only=credit.delayed_report_only + 1,
                manual_source_skipped=credit.manual_source_skipped,
                repayment_transfer=credit.repayment_transfer,
            )

        elif treatment.treatment_type == "credit_repayment":
            credit = CreditAccountStats(
                huabei_expense_confirmed=credit.huabei_expense_confirmed,
                delayed_report_only=credit.delayed_report_only,
                manual_source_skipped=credit.manual_source_skipped,
                repayment_transfer=credit.repayment_transfer + 1,
            )
            transfer = TransferStats(
                slash_direction_candidates=transfer.slash_direction_candidates,
                repayment_transfers=transfer.repayment_transfers + 1,
                fee_expenses=transfer.fee_expenses,
            )

        elif treatment.treatment_type == "manual_source":
            credit = CreditAccountStats(
                huabei_expense_confirmed=credit.huabei_expense_confirmed,
                delayed_report_only=credit.delayed_report_only,
                manual_source_skipped=credit.manual_source_skipped + 1,
                repayment_transfer=credit.repayment_transfer,
            )

        elif treatment.treatment_type == "transfer_candidate":
            # Only count WeChat slash-direction (NEUTRAL) as slash_direction_candidates.
            # Keyword-triggered transfer candidates are still excluded from missing
            # CSV but do NOT increment this counter.
            is_slash = (
                txn.source is SourceType.WECHAT
                and txn.direction is Direction.NEUTRAL
            )
            transfer = TransferStats(
                slash_direction_candidates=transfer.slash_direction_candidates + (1 if is_slash else 0),
                repayment_transfers=transfer.repayment_transfers,
                fee_expenses=transfer.fee_expenses,
            )

        elif treatment.treatment_type == "fee_expense":
            transfer = TransferStats(
                slash_direction_candidates=transfer.slash_direction_candidates,
                repayment_transfers=transfer.repayment_transfers,
                fee_expenses=transfer.fee_expenses + 1,
            )

        elif treatment.treatment_type == "zero_amount":
            policy = config.zero_amount_policy.get("external_zero_amount", "report_only")
            zero = ZeroAmountStats(
                external_zero_amount=zero.external_zero_amount + 1,
                report_only=zero.report_only + (1 if policy in ("report_only", "exclude") else 0),
                included=zero.included + (1 if policy == "include" else 0),
            )

    return credit, transfer, zero, o2o


# ── Internal helpers ────────────────────────────────────────────────────


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="finance-reconcile",
        description="本地对账 CLI — 读取钱迹/微信/支付宝账单，生成疑似漏记 CSV 和月度报告",
    )
    subparsers = parser.add_subparsers(dest="command")
    reconcile_parser = subparsers.add_parser("reconcile", help="执行本地对账")

    reconcile_parser.add_argument(
        "--month", required=True, help="目标月份，格式 YYYY-MM"
    )
    reconcile_parser.add_argument(
        "--qianji-export", required=True, help="钱迹导出账单 CSV 路径"
    )
    reconcile_parser.add_argument(
        "--wechat-bill", required=True, help="微信支付账单 XLSX 路径"
    )
    reconcile_parser.add_argument(
        "--alipay-bill", required=True, help="支付宝交易明细 CSV 路径"
    )
    reconcile_parser.add_argument(
        "--qianji-template", required=True, help="钱迹导入模板 CSV 路径"
    )
    reconcile_parser.add_argument(
        "--output-dir", required=True, help="输出目录路径"
    )
    reconcile_parser.add_argument(
        "--rules-config",
        required=False,
        default=None,
        help="规则配置文件 JSON 路径（可选，不传则使用内置默认规则）",
    )
    reconcile_parser.add_argument(
        "--balance-text",
        required=False,
        default=None,
        help="余额文本内容（可选，与 --balance-file 互斥）",
    )
    reconcile_parser.add_argument(
        "--balance-file",
        required=False,
        default=None,
        help="余额文本文件路径（可选，与 --balance-text 互斥）",
    )

    parsed = parser.parse_args(argv)
    if parsed.command != "reconcile":
        parser.print_help()
        raise SystemExit(2)

    return parsed


def _compute_stats(
    all_records: list[TransactionRecord],
    filtered_records: list[TransactionRecord],
) -> dict:
    expense_records = [
        r for r in filtered_records if r.direction is Direction.EXPENSE
    ]
    income_records = [
        r for r in filtered_records if r.direction is Direction.INCOME
    ]
    return {
        "total": len(all_records),
        "filtered": len(filtered_records),
        "expense_count": len(expense_records),
        "expense_total": sum((r.amount for r in expense_records), Decimal("0.00")),
        "income_count": len(income_records),
        "income_total": sum((r.amount for r in income_records), Decimal("0.00")),
    }


def _collect_special_with_policy(
    qianji: list[TransactionRecord],
    wechat: list[TransactionRecord],
    alipay: list[TransactionRecord],
    config: RulesConfig,
) -> tuple[list[TransactionRecord], dict[str, int]]:
    """Collect transactions with special types and count by policy."""
    special: list[TransactionRecord] = []
    policy_counts: dict[str, int] = {
        "exclude_missing": 0,
        "report_only": 0,
        "include_expense": 0,
    }
    for record in qianji + wechat + alipay:
        if record.special_type != "普通消费":
            special.append(record)
            policy = resolve_special_policy(record, config)
            policy_counts[policy] = policy_counts.get(policy, 0) + 1
    return special, policy_counts


def _compute_mapping_stats(
    missing: list,
    config: RulesConfig,
) -> dict[str, int]:
    """Count how missing transactions' accounts were mapped."""
    stats = {"exact": 0, "contains": 0, "source_default": 0, "fallback_default": 0}
    for m in missing:
        result = map_account(m.transaction, config)
        key = result.match_type
        if key in stats:
            stats[key] += 1
        else:
            stats[key] = 1
    return stats


def _compute_category_stats(missing: list) -> dict[str, int]:
    """Count how many missing transactions matched a category rule."""
    matched = sum(
        1 for m in missing if m.suggested_qianji_category != "待分类"
    )
    return {
        "matched": matched,
        "fallback_uncategorized": len(missing) - matched,
    }


def _compute_weak_match_stats(
    matches: list[MatchResult],
    config: RulesConfig,
) -> dict[str, int]:
    """Count weak match candidates and confirmed matches.

    Counts actual candidate count from MatchResult.weak_match_candidates,
    not just the number of external transactions that have candidates.
    """
    confirmed = sum(1 for m in matches if m.level is MatchLevel.WEAK)
    candidates = sum(len(m.weak_match_candidates) for m in matches)
    return {
        "candidates": candidates,
        "confirmed": confirmed,
    }


def _compute_unmatched_reasons(matches: list[MatchResult]) -> list[dict]:
    """Aggregate unmatched reason distribution."""
    from collections import Counter

    reason_counts: Counter = Counter()
    for m in matches:
        if m.level is MatchLevel.UNMATCHED:
            # Simplify the reason for grouping
            if "弱匹配候选" in m.reason:
                reason_counts["存在弱匹配候选但未确认"] += 1
            else:
                reason_counts["未找到匹配的钱迹流水"] += 1

    return [
        {"reason": reason, "count": count}
        for reason, count in reason_counts.most_common()
    ]


def _source_type_label(source_type: SourceType) -> str:
    """Human-readable label for a SourceType enum value."""
    labels = {
        SourceType.QIANJI_EXPORT: "钱迹导出账单",
        SourceType.QIANJI_IMPORT_TEMPLATE: "钱迹导入模板",
        SourceType.WECHAT: "微信账单",
        SourceType.ALIPAY: "支付宝账单",
    }
    return labels.get(source_type, source_type.value)


def _contains_sensitive_content(path: Path) -> bool:
    """Heuristic check: scan output file for field names that should not
    appear in terminal/summary output.  This is a safety net, not exhaustive."""
    sensitive_headers = {"交易单号", "商户单号", "对方账号", "交易订单号", "商家订单号"}
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except Exception:
        return False
    for header in sensitive_headers:
        if header in text:
            return True
    return False


def main() -> int:
    """``python -m finance_core.cli`` entry point."""
    return run_reconcile_cli(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
