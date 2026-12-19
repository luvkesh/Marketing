"""A brand's festivals, holidays, travel seasons and sales (growth backlog G.6.1). Starter
dates are data a person adds and then changes or removes like any other."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

KINDS = ("festival", "holiday", "travel_season", "sale")
SOURCES = ("starter", "person")
STATUSES = ("active", "removed")
MAX_NAME = 120
MAX_REGIONS = 40
MAX_LEAD_DAYS = 180


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class SeasonEvent(IdMixin, TimestampMixin, Base):
    __tablename__ = "season_event"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        # A starter date is added once per brand, even after a person removed it.
        Index(
            "uq_season_event_starter",
            "brand_id",
            "starter_key",
            unique=True,
            postgresql_where=text("starter_key IS NOT NULL"),
        ),
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint(_in("source", SOURCES), name="source_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint("ends_on >= starts_on", name="ends_after_start"),
        CheckConstraint("ends_on - starts_on <= 120", name="at_most_120_days"),
        CheckConstraint(f"lead_days BETWEEN 0 AND {MAX_LEAD_DAYS}", name="lead_days_range"),
        CheckConstraint(f"cardinality(regions) <= {MAX_REGIONS}", name="regions_limit"),
        CheckConstraint("(source = 'starter') = (starter_key IS NOT NULL)", name="starter_keyed"),
        CheckConstraint("(status = 'removed') = (removed_at IS NOT NULL)", name="removed_has_time"),
        Index("ix_season_event_brand_dates", "brand_id", "starts_on"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(MAX_NAME))
    kind: Mapped[str] = mapped_column(String(20))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    # ISO 3166-2 codes (IN, IN-KL) where it applies; empty for everywhere the brand sells.
    regions: Mapped[list[str]] = mapped_column(
        ARRAY(String(10)), default=list, server_default=text("'{}'")
    )
    # Days before it starts to begin planning for it.
    lead_days: Mapped[int] = mapped_column(SmallInteger)
    note: Mapped[str | None] = mapped_column(String(500))
    source: Mapped[str] = mapped_column(String(10))
    starter_key: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(10))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    updated_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
