"""Alembic CLI entry point for ``finance-core-db-init``.

Usage::

    finance-core-db-init          # upgrade to head
    finance-core-db-init downgrade  # downgrade one revision
"""

from __future__ import annotations

import logging
import os
import sys

logger = logging.getLogger(__name__)


def cli_init() -> None:
    """Run Alembic migrations (upgrade to head by default)."""
    import argparse

    from alembic import command
    from alembic.config import Config

    # Path to the alembic.ini inside this package
    _migrations_dir = os.path.dirname(os.path.abspath(__file__))
    _alembic_ini = os.path.join(_migrations_dir, "alembic.ini")

    if not os.path.exists(_alembic_ini):
        print(f"错误: 找不到 alembic.ini: {_alembic_ini}", file=sys.stderr)
        sys.exit(1)

    parser = argparse.ArgumentParser(
        description="finance-core 数据库迁移工具"
    )
    parser.add_argument(
        "action",
        nargs="?",
        default="upgrade",
        choices=["upgrade", "downgrade", "history", "current"],
        help="迁移操作 (默认: upgrade)",
    )
    parser.add_argument(
        "--revision",
        default="head",
        help="目标版本 (默认: head，即最新版本)",
    )
    args = parser.parse_args()

    alembic_cfg = Config(_alembic_ini)

    # Set script_location to the absolute path of the migrations directory
    # because Alembic resolves relative paths from CWD, not from alembic.ini.
    alembic_cfg.set_main_option("script_location", _migrations_dir)

    # Ensure finance_core can be imported
    _src = os.path.abspath(
        os.path.join(_migrations_dir, "..", "..", "..", "..", "src")
    )
    if _src not in sys.path:
        sys.path.insert(0, _src)

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)-5.5s [alembic] %(message)s",
        stream=sys.stderr,
    )

    if args.action == "upgrade":
        logger.info("执行数据库迁移 → head …")
        command.upgrade(alembic_cfg, args.revision)
        logger.info("数据库迁移完成")
    elif args.action == "downgrade":
        logger.info("回滚数据库迁移 → -1 …")
        command.downgrade(alembic_cfg, "-1")
        logger.info("数据库回滚完成")
    elif args.action == "history":
        command.history(alembic_cfg)
    elif args.action == "current":
        command.current(alembic_cfg)
