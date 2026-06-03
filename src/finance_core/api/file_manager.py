"""File upload, storage, validation, and cleanup management."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from finance_core.api.config import FINANCE_CORE_RETENTION_DAYS, FINANCE_CORE_UPLOAD_DIR
from finance_core.models import SourceType
from finance_core.parsers import detect_source, parse_bill_file
from finance_core.exporters import read_qianji_import_template

# Role → expected SourceType mapping
_ROLE_SOURCE_MAP: dict[str, SourceType] = {
    "qianji_export": SourceType.QIANJI_EXPORT,
    "wechat": SourceType.WECHAT,
    "alipay": SourceType.ALIPAY,
    "qianji_import_template": SourceType.QIANJI_IMPORT_TEMPLATE,
}


def ensure_upload_dir() -> None:
    """Create the upload base directory if it doesn't exist."""
    FINANCE_CORE_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def task_dir(task_id: str) -> Path:
    """Return the task-specific upload directory."""
    return FINANCE_CORE_UPLOAD_DIR / task_id


def result_dir(task_id: str) -> Path:
    """Return the task result directory."""
    return task_dir(task_id) / "result"


def save_upload(task_id: str, filename: str, content: bytes) -> Path:
    """Save an uploaded file to the task directory.

    Returns the path to the saved file.
    """
    td = task_dir(task_id)
    td.mkdir(parents=True, exist_ok=True)
    filepath = td / filename
    filepath.write_bytes(content)
    return filepath


def detect_and_validate_file(
    filepath: Path, expected_role: str | None = None
) -> tuple[SourceType, int]:
    """Auto-detect file source type and optionally validate against expected role.

    Args:
        filepath: Path to the uploaded file.
        expected_role: If provided, validate that the detected source matches.

    Returns:
        Tuple of (detected_source_type, row_count).

    Raises:
        ValueError: If source detection fails or role mismatch.
    """
    detected = detect_source(str(filepath))

    if expected_role is not None:
        expected_source = _ROLE_SOURCE_MAP.get(expected_role)
        if expected_source is None:
            raise ValueError(f"未知文件角色: {expected_role}")
        if detected is not expected_source:
            raise ValueError(
                f"文件角色不匹配：期望 {expected_source.value}，实际检测到 {detected.value}"
            )

    # Count rows (excluding header)
    try:
        if detected is SourceType.QIANJI_IMPORT_TEMPLATE:
            template = read_qianji_import_template(str(filepath))
            row_count = 0  # Templates don't have data rows
        else:
            records = parse_bill_file(str(filepath))
            row_count = len(records)
    except Exception:
        row_count = 0

    return detected, row_count


def cleanup_task_files(task_id: str, keep_results: bool = True) -> None:
    """Clean up original uploaded files from a task directory.

    Args:
        task_id: The task ID.
        keep_results: If True, keep the result/ subdirectory.
    """
    td = task_dir(task_id)
    if not td.exists():
        return

    result = result_dir(task_id)
    if keep_results and result.exists():
        # Move results up to td temporarily, then restore
        for item in td.iterdir():
            if item.name != "result":
                if item.is_file():
                    item.unlink()
                elif item.is_dir():
                    shutil.rmtree(item)
    else:
        shutil.rmtree(td)


def cleanup_expired_tasks() -> int:
    """Clean up task directories older than retention_days.

    Returns the number of cleaned directories.
    """
    if not FINANCE_CORE_UPLOAD_DIR.exists():
        return 0

    retention_seconds = FINANCE_CORE_RETENTION_DAYS * 86400
    now = time.time()
    cleaned = 0

    for child in FINANCE_CORE_UPLOAD_DIR.iterdir():
        if child.is_dir():
            try:
                mtime = child.stat().st_mtime
                if now - mtime > retention_seconds:
                    shutil.rmtree(child)
                    cleaned += 1
            except OSError:
                pass

    return cleaned
