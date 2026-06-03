"""Business orchestration layer — coordinates finance_core modules for API.

Manages task lifecycle, file storage, and reconciliation execution.
"""

from __future__ import annotations

import json
import logging
import random
import string
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from finance_core.api.config import FINANCE_CORE_UPLOAD_DIR
from finance_core.api.file_manager import (
    _ROLE_SOURCE_MAP,
    cleanup_task_files,
    detect_and_validate_file,
    result_dir,
    save_upload,
    task_dir,
)
from finance_core.api.schemas import (
    BalanceResponse,
    FileUploadResponse,
    ReconcileResponse,
    ReconcileResultSummary,
    TaskResponse,
)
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
    TransferStats,
    ZeroAmountStats,
)
from finance_core.parsers import parse_bill_file
from finance_core.periods import filter_transactions_by_month
from finance_core.reports import build_markdown_report, build_summary_json
from finance_core.rules import map_account, resolve_special_policy
from finance_core.transaction_rules import classify_transaction_treatment

logger = logging.getLogger(__name__)

# ── Allowed states for transition validation ────────────────────────────────

_ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "created": {"files_uploaded", "failed"},
    "files_uploaded": {"files_uploaded", "reconciling", "failed"},
    "reconciling": {"completed", "failed"},
    "completed": set(),
    "failed": set(),
}


# ── In-memory task store ────────────────────────────────────────────────────


@dataclass
class TaskState:
    task_id: str
    month: str
    status: str  # created | files_uploaded | reconciling | completed | failed
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    error_message: str | None = None
    files: dict[str, "FileInfo"] = field(default_factory=dict)
    balance_text: str | None = None
    rules_config_dict: dict | None = None
    result_json: dict | None = None


@dataclass
class FileInfo:
    file_id: str
    role: str
    detected_source: str
    filename: str
    saved_path: Path
    row_count: int
    uploaded_at: datetime


# ── Global task store (in-memory, lost on restart — acceptable for v1) ──────

_tasks: dict[str, TaskState] = {}


# ── Helpers ─────────────────────────────────────────────────────────────────

_EXPECTED_ROLES = {"qianji_export", "wechat", "alipay", "qianji_import_template"}


def _generate_task_id() -> str:
    """Generate a unique task ID: tsk_{YYYYMMDD}_{6 random alphanumeric}."""
    date_str = datetime.now().strftime("%Y%m%d")
    suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
    return f"tsk_{date_str}_{suffix}"


def _generate_file_id() -> str:
    """Generate a short file ID."""
    suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
    return f"f_{suffix}"


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def _transition(task: TaskState, new_status: str) -> None:
    """Validate and execute a state transition."""
    allowed = _ALLOWED_TRANSITIONS.get(task.status, set())
    if new_status not in allowed:
        raise ValueError(
            f"任务状态不允许从 {task.status} 转换到 {new_status}"
        )
    task.status = new_status
    task.updated_at = _now()
    if new_status in ("completed", "failed"):
        task.completed_at = task.updated_at


# ── Public API ──────────────────────────────────────────────────────────────


def create_task(month: str) -> TaskResponse:
    """Create a new reconciliation task.

    Raises:
        ValueError: If the month format is invalid.
    """
    # Validate month format
    from finance_core.periods import parse_month
    parse_month(month)

    task_id = _generate_task_id()
    now = _now()

    task = TaskState(
        task_id=task_id,
        month=month,
        status="created",
        created_at=now,
        updated_at=now,
    )
    _tasks[task_id] = task

    logger.info("任务已创建 task_id=%s month=%s", task_id, month)
    return _task_to_response(task)


def upload_file(
    task_id: str,
    filename: str,
    content: bytes,
    role: str | None = None,
) -> FileUploadResponse:
    """Upload a bill file for a task.

    Args:
        task_id: The task ID.
        filename: Original filename.
        content: File content bytes.
        role: Expected role (qianji_export, wechat, alipay, qianji_import_template).
              If None, auto-detect.

    Returns:
        FileUploadResponse with file metadata.

    Raises:
        ValueError: On validation errors.
    """
    task = _tasks.get(task_id)
    if task is None:
        raise ValueError(f"任务不存在: {task_id}")

    if task.status not in ("created", "files_uploaded"):
        raise ValueError(f"任务状态不允许上传文件: {task.status}")

    # Save file
    filepath = save_upload(task_id, filename, content)

    # Detect source type
    try:
        detected, row_count = detect_and_validate_file(filepath, role)
    except ValueError as e:
        # Clean up the saved file on detection failure
        try:
            filepath.unlink()
        except OSError:
            pass
        raise ValueError(f"文件识别失败: {e}")

    # Determine role
    resolved_role = role if role else _source_to_role(detected)

    # Check for duplicate role upload
    if resolved_role in task.files:
        logger.warning("重复上传角色 %s task_id=%s", resolved_role, task_id)
        raise ValueError(f"该角色文件已上传: {resolved_role}")

    file_id = _generate_file_id()
    file_info = FileInfo(
        file_id=file_id,
        role=resolved_role,
        detected_source=detected.value,
        filename=filename,
        saved_path=filepath,
        row_count=row_count,
        uploaded_at=_now(),
    )
    task.files[resolved_role] = file_info

    # Transition to files_uploaded if all roles present, or at least some
    if task.status == "created":
        _transition(task, "files_uploaded")

    logger.info(
        "文件已上传 task_id=%s role=%s filename=%s row_count=%d",
        task_id, resolved_role, filename, row_count,
    )
    return FileUploadResponse(
        file_id=file_id,
        role=resolved_role,
        detected_source=detected.value,
        filename=filename,
        row_count=row_count,
        uploaded_at=file_info.uploaded_at,
    )


def submit_balance(task_id: str, balance_text: str) -> BalanceResponse:
    """Submit balance text for a task.

    Raises:
        ValueError: If task not found or status doesn't allow.
    """
    task = _tasks.get(task_id)
    if task is None:
        raise ValueError(f"任务不存在: {task_id}")

    if task.status not in ("created", "files_uploaded"):
        raise ValueError(f"任务状态不允许提交余额: {task.status}")

    # Parse to validate
    balance_snapshot = load_balance_input(balance_text=balance_text)
    if balance_snapshot is None:
        raise ValueError("余额文本解析失败")

    task.balance_text = balance_text

    logger.info("余额已提交 task_id=%s accounts=%d liabilities=%d",
                task_id,
                len(balance_snapshot.asset_accounts),
                len(balance_snapshot.liability_accounts))

    return BalanceResponse(
        provided=True,
        account_count=len(balance_snapshot.asset_accounts),
        liability_count=len(balance_snapshot.liability_accounts),
    )


def trigger_reconcile(
    task_id: str, rules_config: dict | None = None
) -> ReconcileResponse:
    """Trigger reconciliation for a task.

    Orchestrates the full CLI reconciliation pipeline:
    parse → filter → match → stats → export → report → summary.

    Raises:
        ValueError: If task not found, wrong status, or missing files.
    """
    task = _tasks.get(task_id)
    if task is None:
        raise ValueError(f"任务不存在: {task_id}")

    if task.status != "files_uploaded":
        raise ValueError(f"任务状态不允许触发对账: {task.status}")

    # Validate all required files are present
    missing_roles = _EXPECTED_ROLES - set(task.files.keys())
    if missing_roles:
        raise ValueError(f"缺少必要文件: {', '.join(sorted(missing_roles))}")

    # ── Pre-validate rules config before entering reconciling state ────
    if rules_config is not None:
        try:
            config = _build_rules_config_from_dict(rules_config)
        except Exception as e:
            raise ValueError(f"规则配置校验失败: {e}")
    else:
        config = RulesConfig()

    # Update status to reconciling
    _transition(task, "reconciling")
    logger.info("对账开始 task_id=%s month=%s", task_id, task.month)

    try:
        start_time = time.monotonic()

        # Parse files
        qianji_all = _parse_task_file(task, "qianji_export")
        wechat_all = _parse_task_file(task, "wechat")
        alipay_all = _parse_task_file(task, "alipay")
        template = read_qianji_import_template(
            str(task.files["qianji_import_template"].saved_path)
        )

        # Filter by month
        qianji_filtered = filter_transactions_by_month(qianji_all, task.month)
        wechat_filtered = filter_transactions_by_month(wechat_all, task.month)
        alipay_filtered = filter_transactions_by_month(alipay_all, task.month)

        # Reconcile
        external_all = wechat_filtered + alipay_filtered
        matches = reconcile_transactions(qianji_filtered, external_all, config)
        missing = find_missing_transactions(qianji_filtered, external_all, config)

        # Compute statistics (same as CLI)
        qianji_stats = _compute_stats(qianji_all, qianji_filtered)
        wechat_stats = _compute_stats(wechat_all, wechat_filtered)
        alipay_stats = _compute_stats(alipay_all, alipay_filtered)

        match_stats = {
            "strong": sum(1 for m in matches if m.level is MatchLevel.STRONG),
            "medium": sum(1 for m in matches if m.level is MatchLevel.MEDIUM),
            "weak": sum(1 for m in matches if m.level is MatchLevel.WEAK),
            "unmatched": sum(1 for m in matches if m.level is MatchLevel.UNMATCHED),
        }

        # Special transactions
        special_transactions, special_policy_stats = _collect_special_with_policy(
            qianji_filtered, wechat_filtered, alipay_filtered, config
        )

        # Mapping stats
        mapping_stats = _compute_mapping_stats(missing, config)

        # Category stats
        category_stats = _compute_category_stats(missing)

        # Weak match stats
        weak_match_stats = _compute_weak_match_stats(matches, config)

        # Unmatched reasons
        unmatched_reasons = _compute_unmatched_reasons(matches)

        missing_total = str(
            sum((m.transaction.amount for m in missing), Decimal("0.00"))
        )

        # Balance check
        balance_snapshot = None
        if task.balance_text:
            try:
                balance_snapshot = load_balance_input(
                    balance_text=task.balance_text
                )
            except Exception:
                pass

        balance_check = build_balance_check(
            balance_snapshot, qianji_filtered, missing
        )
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

        # Spec 3.5 stats
        credit_stats, transfer_st, zero_st, o2o_stats = _compute_spec35_stats(
            external_all, matches, config
        )

        # Generate output files
        month_str = task.month
        rd = result_dir(task_id)
        rd.mkdir(parents=True, exist_ok=True)

        output_files = {
            "missing_csv": f"missing-qianji-import-{month_str}.csv",
            "report_md": f"reconcile-report-{month_str}.md",
            "summary_json": f"summary-{month_str}.json",
        }

        # Missing CSV
        csv_path = rd / output_files["missing_csv"]
        csv_content = export_qianji_import_csv(
            str(task.files["qianji_import_template"].saved_path),
            missing,
        )
        csv_path.write_text(csv_content + "\n", encoding="utf-8-sig")

        # Markdown report
        rules_config_label = (
            "自定义配置" if rules_config is not None else "内置默认规则"
        )
        report = build_markdown_report(
            month=month_str,
            processed_at=_now(),
            input_files=_build_input_file_details(task),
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
        report_path = rd / output_files["report_md"]
        report_path.write_text(report, encoding="utf-8")

        # JSON summary
        rule_stats = {
            "rules_config": rules_config_label,
            "weak_match_mode": config.weak_match_mode,
        }

        balance_check_data = {
            "provided": balance_check.provided,
            "total_assets": str(balance_check.total_assets) if balance_check.total_assets is not None else None,
            "ledger_assets_estimate": str(balance_check.ledger_assets_estimate) if balance_check.ledger_assets_estimate is not None else None,
            "difference": str(balance_check.difference) if balance_check.difference is not None else None,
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
            {"level": a.level, "code": a.code, "message": a.message}
            for a in alerts
        ]

        summary_json = build_summary_json(
            month=month_str,
            processed_at=_now(),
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
        summary_path = rd / output_files["summary_json"]
        summary_path.write_text(
            json.dumps(summary_json, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        task.result_json = summary_json

        processing_time = round(time.monotonic() - start_time, 2)

        # Clean up original files (keep results)
        cleanup_task_files(task_id, keep_results=True)

        # Update to completed
        _transition(task, "completed")
        logger.info(
            "对账完成 task_id=%s month=%s time=%.1fs missing=%d",
            task_id, month_str, processing_time, len(missing),
        )

        return ReconcileResponse(
            task_id=task_id,
            status="completed",
            result_files=output_files,
            summary=ReconcileResultSummary(
                month=month_str,
                qianji_filtered=qianji_stats["filtered"],
                wechat_filtered=wechat_stats["filtered"],
                alipay_filtered=alipay_stats["filtered"],
                match_strong=match_stats["strong"],
                match_medium=match_stats["medium"],
                match_weak=match_stats["weak"],
                match_unmatched=match_stats["unmatched"],
                missing_count=len(missing),
                missing_total=missing_total,
                processing_time_seconds=processing_time,
            ),
        )

    except Exception as e:
        # Transition to failed with sanitized error
        error_msg = _sanitize_error(str(e))
        _transition(task, "failed")
        task.error_message = error_msg
        logger.error("对账失败 task_id=%s error=%s", task_id, error_msg)
        return ReconcileResponse(
            task_id=task_id,
            status="failed",
        )


def get_task_status(task_id: str) -> TaskResponse | None:
    """Get current task status."""
    task = _tasks.get(task_id)
    if task is None:
        return None
    return _task_to_response(task)


def get_reconcile_result(task_id: str) -> dict | None:
    """Get the reconciliation result JSON summary."""
    task = _tasks.get(task_id)
    if task is None or task.result_json is None:
        return None
    return task.result_json


def get_result_file_path(task_id: str, file_id: str) -> Path | None:
    """Get the path to a result file for download."""
    task = _tasks.get(task_id)
    if task is None:
        return None

    rd = result_dir(task_id)

    # file_id can be one of: missing_csv, report_md, summary_json
    file_map = {
        "missing_csv": f"missing-qianji-import-{task.month}.csv",
        "report_md": f"reconcile-report-{task.month}.md",
        "summary_json": f"summary-{task.month}.json",
    }

    if file_id not in file_map:
        # Try looking up by direct filename
        filepath = rd / file_id
        if filepath.exists():
            return filepath
        return None

    filepath = rd / file_map[file_id]
    if filepath.exists():
        return filepath
    return None


# ── Internal helpers ────────────────────────────────────────────────────────


def _task_to_response(task: TaskState) -> TaskResponse:
    return TaskResponse(
        task_id=task.task_id,
        month=task.month,
        status=task.status,
        created_at=task.created_at,
        updated_at=task.updated_at,
        completed_at=task.completed_at,
        error_message=task.error_message,
    )


def _source_to_role(source: SourceType) -> str:
    role_map = {
        SourceType.QIANJI_EXPORT: "qianji_export",
        SourceType.WECHAT: "wechat",
        SourceType.ALIPAY: "alipay",
        SourceType.QIANJI_IMPORT_TEMPLATE: "qianji_import_template",
    }
    return role_map[source]


def _parse_task_file(task: TaskState, role: str) -> list[TransactionRecord]:
    """Parse a task's uploaded file by role."""
    file_info = task.files.get(role)
    if file_info is None:
        raise ValueError(f"缺少文件角色: {role}")
    return parse_bill_file(str(file_info.saved_path))


def _build_rules_config_from_dict(data: dict) -> RulesConfig:
    """Build a RulesConfig from a JSON dict (validates through config module)."""
    # Write to temp file and use existing loader
    import tempfile
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    ) as f:
        json.dump(data, f)
        temp_path = f.name
    try:
        return load_rules_config(temp_path)
    finally:
        Path(temp_path).unlink(missing_ok=True)


def _build_input_file_details(task: TaskState) -> list[dict[str, str]]:
    """Build input file details for the report."""
    role_labels = {
        "qianji_export": "钱迹导出账单",
        "wechat": "微信账单",
        "alipay": "支付宝账单",
        "qianji_import_template": "钱迹导入模板",
    }
    source_labels = {
        "qianji_export": "钱迹导出账单",
        "wechat": "微信账单",
        "alipay": "支付宝账单",
        "qianji_import_template": "钱迹导入模板",
    }
    details = []
    for role, info in task.files.items():
        details.append({
            "role": role_labels.get(role, role),
            "filename": info.filename,
            "detected": source_labels.get(info.detected_source, info.detected_source),
            "status": "✓",
        })
    return details


def _sanitize_error(error_msg: str) -> str:
    """Sanitize error messages to avoid exposing sensitive data.

    Strips absolute file paths and removes raw field-values that may
    contain counterparty, description, account names, order numbers,
    bank card numbers, or balance values leaked by downstream modules.

    This is a defense-in-depth measure; core modules already sanitize
    their error messages, but any leak is caught here before reaching
    the API response.
    """
    import re

    # Remove absolute paths — keep only the final path component
    error_msg = re.sub(r"(?:/[^\s]*)+/([^/\s]+)", r"\1", error_msg)

    # Strip known sensitive CSV/JSON field patterns that might leak
    # e.g. "dict contains fields not in fieldnames: 'xxx'" is safe
    # but raw content dumps are not.  Remove long quoted strings
    # that look like they could be counterparty, data dumps, etc.
    # (Whitelist short, safe patterns from our own error messages.)

    # Remove Python repr/str dumps of dicts/lists containing sensitive keys
    sensitive_key_pattern = (
        r"'(?:交易对方|商户单号|交易单号|交易订单号|商家订单号|"
        r"对方账号|备注|商品说明|商品|账户[12]|银行卡号)'"
        r"\s*[:=]\s*'[^']*'"
    )
    error_msg = re.sub(sensitive_key_pattern, "'<已脱敏>'", error_msg)

    return error_msg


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
    confirmed = sum(1 for m in matches if m.level is MatchLevel.WEAK)
    candidates = sum(len(m.weak_match_candidates) for m in matches)
    return {
        "candidates": candidates,
        "confirmed": confirmed,
    }


def _compute_unmatched_reasons(matches: list[MatchResult]) -> list[dict]:
    from collections import Counter
    reason_counts: Counter = Counter()
    for m in matches:
        if m.level is MatchLevel.UNMATCHED:
            if "弱匹配候选" in m.reason:
                reason_counts["存在弱匹配候选但未确认"] += 1
            else:
                reason_counts["未找到匹配的钱迹流水"] += 1
    return [
        {"reason": reason, "count": count}
        for reason, count in reason_counts.most_common()
    ]


def _compute_spec35_stats(
    external_all: list[TransactionRecord],
    matches: list[MatchResult],
    config: RulesConfig,
) -> tuple[CreditAccountStats, TransferStats, ZeroAmountStats, OneToOneMatchStats]:
    """Compute Spec 3.5 statistics (mirrors CLI logic)."""
    credit = CreditAccountStats()
    transfer = TransferStats()
    zero = ZeroAmountStats()

    used_qianji_ids: set[int] = set()
    for m in matches:
        if m.qianji is not None and m.level in (
            MatchLevel.STRONG,
            MatchLevel.MEDIUM,
            MatchLevel.WEAK,
        ):
            used_qianji_ids.add(id(m.qianji))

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

    for txn in external_all:
        treatment = classify_transaction_treatment(txn, config, is_external=True)

        if treatment.treatment_type == "normal_expense":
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
