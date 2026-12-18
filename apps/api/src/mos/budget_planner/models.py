"""Saved budget scenarios (backlog H.4.2).

``budget_scenario``: a "what if" the brand asked, kept with its inputs and the forecast it
gave (curves, per-channel spend and forecast counts, each a ``MetricValue`` classified
``forecast``), so it can be read again as it was. Insert only: a new question is a new row.
"""

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, SmallInteger, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

METRICS = ("clicks", "conversions", "impressions")
REALMS = ("live", "demo", "test")
MAX_HORIZON = 92


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class BudgetScenario(IdMixin, TimestampMixin, Base):
    __tablename__ = "budget_scenario"
    __table_args__ = (
        brand_fk(),
        CheckConstraint(_in("metric", METRICS), name="metric_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(f"horizon_days BETWEEN 1 AND {MAX_HORIZON}", name="horizon_range"),
        CheckConstraint("history_first <= history_last", name="history_order"),
        Index("ix_budget_scenario_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3))
    metric: Mapped[str] = mapped_column(String(20))
    horizon_days: Mapped[int] = mapped_column(SmallInteger)
    history_first: Mapped[date] = mapped_column(Date)
    history_last: Mapped[date] = mapped_column(Date)
    method: Mapped[str] = mapped_column(String(20))
    # What was asked (the move or the new split), as sent.
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # What it gave: curves, channels and totals (MetricValue envelopes).
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
