"""Tests for Alembic migrations."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest


def _project_root():
    return os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..")
    )


@pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL not set — skipping migration test",
)
class TestMigrations:
    """Integration tests for Alembic migrations."""

    def test_upgrade_creates_all_tables(self):
        """Run upgrade → all tables should exist."""
        db_url = os.environ["TEST_DATABASE_URL"]
        # Convert async URL to sync for psql check
        sync_url = db_url.replace("+asyncpg", "+psycopg2").replace(
            "postgresql+psycopg2", "postgresql"
        )

        # Run the migration
        result = subprocess.run(
            [sys.executable, "-m", "finance_core.db.migrations", "upgrade"],
            cwd=_project_root(),
            capture_output=True,
            text=True,
            env={**os.environ, "FINANCE_CORE_DATABASE_URL": db_url},
        )
        assert result.returncode == 0, f"Migration failed: {result.stderr}"

        expected_tables = [
            "task", "bill_file", "transaction_record",
            "transaction_match", "missing_transaction", "monthly_report",
        ]

        # Verify tables exist via psql
        # Extract connection params
        # postgresql+asyncpg://finance:finance@localhost:5432/finance_core_test
        db_parts = db_url.replace("postgresql+asyncpg://", "")
        user_pass, host_db = db_parts.split("@")
        user, password = user_pass.split(":")
        host_port, dbname = host_db.split("/")
        host = host_port.split(":")[0]

        for table in expected_tables:
            check_result = subprocess.run(
                [
                    "psql",
                    "-h", host,
                    "-U", user,
                    "-d", dbname,
                    "-t", "-c",
                    f"SELECT tablename FROM pg_catalog.pg_tables WHERE tablename = '{table}'",
                ],
                capture_output=True,
                text=True,
                env={**os.environ, "PGPASSWORD": password},
            )
            assert table in check_result.stdout, (
                f"Table {table} not found: {check_result.stderr}"
            )

    def test_idempotent_upgrade(self):
        """Running upgrade twice should succeed without errors."""
        db_url = os.environ["TEST_DATABASE_URL"]

        result = subprocess.run(
            [sys.executable, "-m", "finance_core.db.migrations", "upgrade"],
            cwd=_project_root(),
            capture_output=True,
            text=True,
            env={**os.environ, "FINANCE_CORE_DATABASE_URL": db_url},
        )
        assert result.returncode == 0, (
            f"Second migration failed: {result.stderr}"
        )

    def test_downgrade_and_upgrade(self):
        """Downgrade then upgrade should work."""
        db_url = os.environ["TEST_DATABASE_URL"]

        # Downgrade
        result = subprocess.run(
            [sys.executable, "-m", "finance_core.db.migrations", "downgrade"],
            cwd=_project_root(),
            capture_output=True,
            text=True,
            env={**os.environ, "FINANCE_CORE_DATABASE_URL": db_url},
        )
        assert result.returncode == 0, f"Downgrade failed: {result.stderr}"

        # Upgrade again
        result = subprocess.run(
            [sys.executable, "-m", "finance_core.db.migrations", "upgrade"],
            cwd=_project_root(),
            capture_output=True,
            text=True,
            env={**os.environ, "FINANCE_CORE_DATABASE_URL": db_url},
        )
        assert result.returncode == 0, f"Re-upgrade failed: {result.stderr}"
