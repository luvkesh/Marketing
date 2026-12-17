"""What the optimization module stores (backlog 8.2.1; DATABASE_SCHEMA.md §2.6).

- ``optimization_threshold``: the organization's own sufficiency thresholds (AUTONOMY_POLICY.md
  §5), one row per organization. An organization without one uses the platform minimums.
  They may be raised, never set below the platform minimums nor above its maximums (checked
  in code and by the database). Changed only by a person with ``governance.manage``,
  audited.
"""

from typing import Final
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin

# The platform's bounds: (minimum, maximum) per threshold. The minimums are §5's defaults.
BOUNDS: Final[dict[str, tuple[int, int]]] = {
    "min_impressions": (1_000, 10_000_000),
    "min_conversions": (30, 100_000),
    "min_clicks": (30, 1_000_000),
    "cooling_off_hours": (72, 720),
}


class OptimizationThreshold(IdMixin, TimestampMixin, Base):
    __tablename__ = "optimization_threshold"
    __table_args__ = (
        UniqueConstraint("organization_id"),
        *(
            CheckConstraint(f"{column} BETWEEN {low} AND {high}", name=f"{column}_bounds")
            for column, (low, high) in BOUNDS.items()
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    # Per arm: impressions, and conversions (or clicks for a traffic objective).
    min_impressions: Mapped[int] = mapped_column(Integer)
    min_conversions: Mapped[int] = mapped_column(Integer)
    min_clicks: Mapped[int] = mapped_column(Integer)
    # No change to the same thing within this many hours, unless it is a safety pause.
    cooling_off_hours: Mapped[int] = mapped_column(Integer)
    updated_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
