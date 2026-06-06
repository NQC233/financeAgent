"""Initial migration — create all core tables.

Revision ID: 001
Revises: None
Create Date: 2026-06-03

Idempotent: uses IF NOT EXISTS for all CREATE statements.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create all initial tables."""
    # ── task ──────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE IF NOT EXISTS task (
            id              SERIAL PRIMARY KEY,
            task_id         VARCHAR(32) NOT NULL UNIQUE,
            user_id         VARCHAR(64) NOT NULL DEFAULT 'default',
            month           VARCHAR(7) NOT NULL,
            status          VARCHAR(20) NOT NULL DEFAULT 'created',
            balance_text    TEXT,
            rules_config    JSONB,
            error_message   TEXT,
            result_json     JSONB,
            created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            completed_at    TIMESTAMP WITH TIME ZONE
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_task_task_id ON task(task_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_task_user_month ON task(user_id, month)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_task_status ON task(status)"
    )

    # ── bill_file ─────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE IF NOT EXISTS bill_file (
            id              SERIAL PRIMARY KEY,
            task_id         VARCHAR(32) NOT NULL REFERENCES task(task_id),
            file_id         VARCHAR(32) NOT NULL UNIQUE,
            role            VARCHAR(32) NOT NULL,
            detected_source VARCHAR(32) NOT NULL,
            filename        VARCHAR(255) NOT NULL,
            row_count       INTEGER NOT NULL DEFAULT 0,
            uploaded_at     TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_bill_file_task_role UNIQUE (task_id, role)
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_bill_file_task_id ON bill_file(task_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_bill_file_role ON bill_file(task_id, role)"
    )

    # ── transaction_record ────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE IF NOT EXISTS transaction_record (
            id                  SERIAL PRIMARY KEY,
            task_id             VARCHAR(32) NOT NULL REFERENCES task(task_id),
            source              VARCHAR(32) NOT NULL,
            transaction_time    TIMESTAMP WITH TIME ZONE NOT NULL,
            amount              NUMERIC(18, 2) NOT NULL,
            direction           VARCHAR(16) NOT NULL,
            account_name        VARCHAR(255) NOT NULL DEFAULT '',
            counterparty        VARCHAR(255) NOT NULL DEFAULT '',
            category            VARCHAR(128) NOT NULL DEFAULT '',
            subcategory         VARCHAR(128) NOT NULL DEFAULT '',
            description         TEXT NOT NULL DEFAULT '',
            special_type        VARCHAR(64) NOT NULL DEFAULT '普通消费',
            raw_data            JSONB,
            normalized_hash     VARCHAR(64),
            created_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_txn_task_id ON transaction_record(task_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_txn_source ON transaction_record(task_id, source)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_txn_time ON transaction_record(task_id, transaction_time)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_txn_hash ON transaction_record(task_id, normalized_hash)"
    )

    # ── transaction_match ─────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE IF NOT EXISTS transaction_match (
            id                      SERIAL PRIMARY KEY,
            task_id                 VARCHAR(32) NOT NULL REFERENCES task(task_id),
            external_txn_id         INTEGER NOT NULL REFERENCES transaction_record(id),
            qianji_txn_id           INTEGER REFERENCES transaction_record(id),
            match_level             VARCHAR(16) NOT NULL,
            match_reason            TEXT NOT NULL DEFAULT '',
            weak_match_candidates   JSONB,
            created_at              TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_match_task_id ON transaction_match(task_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_match_level ON transaction_match(task_id, match_level)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_match_external ON transaction_match(external_txn_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_match_qianji ON transaction_match(qianji_txn_id)"
    )

    # ── missing_transaction ───────────────────────────────────────────────
    op.execute("""
        CREATE TABLE IF NOT EXISTS missing_transaction (
            id                          SERIAL PRIMARY KEY,
            task_id                     VARCHAR(32) NOT NULL REFERENCES task(task_id),
            external_txn_id             INTEGER NOT NULL REFERENCES transaction_record(id),
            suggested_category          VARCHAR(128) NOT NULL DEFAULT '',
            suggested_subcategory       VARCHAR(128) NOT NULL DEFAULT '',
            suggested_account           VARCHAR(128) NOT NULL DEFAULT '',
            suggested_note              TEXT NOT NULL DEFAULT '',
            treatment_type               VARCHAR(64) NOT NULL DEFAULT 'normal_expense',
            export_status               VARCHAR(32) NOT NULL DEFAULT 'pending',
            created_at                  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_missing_task_id ON missing_transaction(task_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_missing_treatment ON missing_transaction(task_id, treatment_type)"
    )

    # ── monthly_report ────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE IF NOT EXISTS monthly_report (
            id                  SERIAL PRIMARY KEY,
            task_id             VARCHAR(32) NOT NULL UNIQUE REFERENCES task(task_id),
            month               VARCHAR(7) NOT NULL,
            summary_json        JSONB NOT NULL,
            missing_csv_path    VARCHAR(255) NOT NULL DEFAULT '',
            report_md_path      VARCHAR(255) NOT NULL DEFAULT '',
            expense_total       NUMERIC(18, 2),
            income_total        NUMERIC(18, 2),
            missing_count       INTEGER NOT NULL DEFAULT 0,
            missing_amount      NUMERIC(18, 2),
            created_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_report_task_id ON monthly_report(task_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_report_month ON monthly_report(month)"
    )


def downgrade() -> None:
    """Drop all tables in reverse dependency order."""
    op.execute("DROP TABLE IF EXISTS monthly_report CASCADE")
    op.execute("DROP TABLE IF EXISTS missing_transaction CASCADE")
    op.execute("DROP TABLE IF EXISTS transaction_match CASCADE")
    op.execute("DROP TABLE IF EXISTS transaction_record CASCADE")
    op.execute("DROP TABLE IF EXISTS bill_file CASCADE")
    op.execute("DROP TABLE IF EXISTS task CASCADE")
