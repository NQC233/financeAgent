from __future__ import annotations

import argparse
from pathlib import Path

from finance_core import detect_source, parse_bill_file, read_qianji_import_template
from finance_core.models import SourceType


def main() -> None:
    parser = argparse.ArgumentParser(description="Probe real bill file formats without printing transaction details.")
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()

    for path in args.paths:
        source = detect_source(path)
        if source is SourceType.QIANJI_IMPORT_TEMPLATE:
            template = read_qianji_import_template(path)
            print(f"{path.name}: {source.value}, headers={len(template.headers)}")
            continue
        records = parse_bill_file(path)
        print(f"{path.name}: {source.value}, records={len(records)}")


if __name__ == "__main__":
    main()
