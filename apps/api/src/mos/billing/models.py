"""``usage_statement``: one closed calendar month (UTC) of an organization's usage, frozen as
``usage_meter`` computed it from the ledgers (backlog 9.2.1). Append-only: never updated or
deleted by the app, so recomputing the month later can be checked against it."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin


class UsageStatement(IdMixin, Base):
    __tablename__ = "usage_statement"
    __table_args__ = (
        UniqueConstraint("organization_id", "month"),
        CheckConstraint("extract(day FROM month) = 1", name="month_first_day"),
        CheckConstraint("inputs_sha256 ~ '^[0-9a-f]{64}$'", name="sha256_hex"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    # The month's first day; the period is [month, next month) in UTC.
    month: Mapped[date] = mapped_column(Date)
    meter: Mapped[str] = mapped_column(String(40))
    # The figures as MetricValue envelopes, and per ledger its row count and id digest.
    figures: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    ledgers: Mapped[dict[str, Any]] = mapped_column(JSONB)
    inputs_sha256: Mapped[str] = mapped_column(String(64))
    closed_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
