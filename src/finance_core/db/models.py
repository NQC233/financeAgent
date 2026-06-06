"""SQLAlchemy 2.0 ORM models — database persistence layer.

These models are independent of the frozen dataclasses in
``finance_core.models``.  Conversion between the two happens in
``repositories.py`` and ``services.py``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""

    type_annotation_map = {
        # Let JSONB columns use the PostgreSQL JSONB type by default
    }


# ── Task ──────────────────────────────────────────────────────────────────────


class Task(Base):
    __tablename__ = "task"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="default", server_default="default"
    )
    month: Mapped[str] = mapped_column(String(7), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="created", server_default="created"
    )
    balance_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    rules_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships
    bill_files: Mapped[list["BillFile"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )
    transaction_records: Mapped[list["TransactionRecord"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )
    transaction_matches: Mapped[list["TransactionMatch"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )
    missing_transactions: Mapped[list["MissingTransaction"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )
    monthly_report: Mapped["MonthlyReport | None"] = relationship(
        back_populates="task", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("idx_task_task_id", "task_id"),
        Index("idx_task_user_month", "user_id", "month"),
        Index("idx_task_status", "status"),
    )

    def __repr__(self) -> str:
        return (
            f"<Task(task_id={self.task_id!r}, month={self.month!r}, "
            f"status={self.status!r})>"
        )


# ── BillFile ──────────────────────────────────────────────────────────────────


class BillFile(Base):
    __tablename__ = "bill_file"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("task.task_id"), nullable=False, index=True
    )
    file_id: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    detected_source: Mapped[str] = mapped_column(String(32), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
    )

    # Relationships
    task: Mapped["Task"] = relationship(back_populates="bill_files")

    __table_args__ = (
        Index("idx_bill_file_task_id", "task_id"),
        Index("idx_bill_file_role", "task_id", "role"),
        UniqueConstraint("task_id", "role", name="uq_bill_file_task_role"),
    )

    def __repr__(self) -> str:
        return (
            f"<BillFile(file_id={self.file_id!r}, role={self.role!r}, "
            f"task_id={self.task_id!r})>"
        )


# ── TransactionRecord ─────────────────────────────────────────────────────────


class TransactionRecord(Base):
    __tablename__ = "transaction_record"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("task.task_id"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    transaction_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    amount: Mapped[float] = mapped_column(
        Numeric(18, 2), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    account_name: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    counterparty: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    category: Mapped[str] = mapped_column(
        String(128), nullable=False, default=""
    )
    subcategory: Mapped[str] = mapped_column(
        String(128), nullable=False, default=""
    )
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    special_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="普通消费"
    )
    raw_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    normalized_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
    )

    # Relationships
    task: Mapped["Task"] = relationship(back_populates="transaction_records")

    __table_args__ = (
        Index("idx_txn_task_id", "task_id"),
        Index("idx_txn_source", "task_id", "source"),
        Index("idx_txn_time", "task_id", "transaction_time"),
        Index("idx_txn_hash", "task_id", "normalized_hash"),
    )

    def __repr__(self) -> str:
        return (
            f"<TransactionRecord(id={self.id}, source={self.source!r}, "
            f"amount={self.amount})>"
        )


# ── TransactionMatch ──────────────────────────────────────────────────────────


class TransactionMatch(Base):
    __tablename__ = "transaction_match"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("task.task_id"), nullable=False, index=True
    )
    external_txn_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("transaction_record.id"), nullable=False
    )
    qianji_txn_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("transaction_record.id"), nullable=True
    )
    match_level: Mapped[str] = mapped_column(String(16), nullable=False)
    match_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    weak_match_candidates: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
    )

    # Relationships
    task: Mapped["Task"] = relationship(back_populates="transaction_matches")
    external_txn: Mapped["TransactionRecord"] = relationship(
        foreign_keys=[external_txn_id]
    )
    qianji_txn: Mapped["TransactionRecord | None"] = relationship(
        foreign_keys=[qianji_txn_id]
    )

    __table_args__ = (
        Index("idx_match_task_id", "task_id"),
        Index("idx_match_level", "task_id", "match_level"),
        Index("idx_match_external", "external_txn_id"),
        Index("idx_match_qianji", "qianji_txn_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<TransactionMatch(id={self.id}, level={self.match_level!r}, "
            f"external_txn_id={self.external_txn_id})>"
        )


# ── MissingTransaction ────────────────────────────────────────────────────────


class MissingTransaction(Base):
    __tablename__ = "missing_transaction"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("task.task_id"), nullable=False, index=True
    )
    external_txn_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("transaction_record.id"), nullable=False
    )
    suggested_category: Mapped[str] = mapped_column(
        String(128), nullable=False, default=""
    )
    suggested_subcategory: Mapped[str] = mapped_column(
        String(128), nullable=False, default=""
    )
    suggested_account: Mapped[str] = mapped_column(
        String(128), nullable=False, default=""
    )
    suggested_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    treatment_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="normal_expense"
    )
    export_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
    )

    # Relationships
    task: Mapped["Task"] = relationship(back_populates="missing_transactions")
    external_txn: Mapped["TransactionRecord"] = relationship(
        foreign_keys=[external_txn_id]
    )

    __table_args__ = (
        Index("idx_missing_task_id", "task_id"),
        Index("idx_missing_treatment", "task_id", "treatment_type"),
    )

    def __repr__(self) -> str:
        return (
            f"<MissingTransaction(id={self.id}, treatment={self.treatment_type!r})>"
        )


# ── MonthlyReport ─────────────────────────────────────────────────────────────


class MonthlyReport(Base):
    __tablename__ = "monthly_report"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("task.task_id"),
        nullable=False,
        unique=True,
        index=True,
    )
    month: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    summary_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    missing_csv_path: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    report_md_path: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    expense_total: Mapped[float | None] = mapped_column(
        Numeric(18, 2), nullable=True
    )
    income_total: Mapped[float | None] = mapped_column(
        Numeric(18, 2), nullable=True
    )
    missing_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_amount: Mapped[float | None] = mapped_column(
        Numeric(18, 2), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
    )

    # Relationships
    task: Mapped["Task"] = relationship(back_populates="monthly_report")

    __table_args__ = (
        Index("idx_report_task_id", "task_id"),
        Index("idx_report_month", "month"),
    )

    def __repr__(self) -> str:
        return (
            f"<MonthlyReport(task_id={self.task_id!r}, month={self.month!r})>"
        )
