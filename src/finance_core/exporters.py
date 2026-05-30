from __future__ import annotations

import csv
import io
from pathlib import Path

from finance_core.models import MissingTransaction, QianjiImportTemplate
from finance_core.parsers import SourceType, _find_csv_header, _read_csv_rows


def read_qianji_import_template(path: str | Path) -> QianjiImportTemplate:
    rows = _read_csv_rows(Path(path))
    _, headers = _find_csv_header(rows, SourceType.QIANJI_IMPORT_TEMPLATE)
    return QianjiImportTemplate(headers=headers)


def export_qianji_import_csv(template_path: str | Path, missing: list[MissingTransaction]) -> str:
    template = read_qianji_import_template(template_path)
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=template.headers, lineterminator="\n")
    writer.writeheader()
    for item in missing:
        transaction = item.transaction
        writer.writerow(
            {
                "时间": _format_qianji_time(transaction.transaction_time),
                "分类": item.suggested_qianji_category,
                "二级分类": item.suggested_qianji_subcategory,
                "类型": transaction.direction.qianji_label,
                "金额": f"{transaction.amount:.2f}",
                "账户1": item.suggested_account,
                "账户2": "",
                "备注": item.suggested_note,
                "账单标记": "",
                "手续费": "",
                "优惠券": "",
                "标签": "",
                "账单图片": "",
            }
        )
    return output.getvalue().rstrip("\n")


def _format_qianji_time(value) -> str:
    return f"{value.year}/{value.month}/{value.day} {value:%H:%M}"
