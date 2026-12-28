"""What Map Grid stores (docs/ENGINEERING_BACKLOG.md "Map Grid").

Only what Google's terms let us keep (connectors/google_places/README.md): place IDs, and
numbers we work out ourselves. No names, addresses or coordinates from Google.

- ``map_grid_setup``: one per brand: the business's own Google place ID, the search words
  to check (up to five), the grid's size (3, 5, 7 or 9 points a side) and the distance
  between points.
- ``map_grid_check``: one search word checked over the whole grid, at most once a day per
  brand, realm and word. It keeps the setup as it was then.
- ``map_grid_point``: one grid point of a check: its row and column (the centre is the
  business), where the business came in Google's list there (empty when it was not in the
  places Google returned, which ``seen`` counts), and the first three place IDs.
"""

from datetime import date, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

SIZES: Final = (3, 5, 7, 9)
MIN_SPACING_M: Final = 100
MAX_SPACING_M: Final = 5_000
MAX_KEYWORDS: Final = 5
CHECK_STATUSES: Final = ("running", "done")
POINT_STATUSES: Final = ("waiting", "ranked", "failed")
TOP: Final = 3


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class MapGridSetup(IdMixin, TimestampMixin, Base):
    __tablename__ = "map_grid_setup"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id"),
        ForeignKeyConstraint(["updated_by"], ["app_user.id"]),
        CheckConstraint(f"size IN {SIZES}", name="size_valid"),
        CheckConstraint(
            f"spacing_m BETWEEN {MIN_SPACING_M} AND {MAX_SPACING_M}", name="spacing_valid"
        ),
        CheckConstraint("region ~ '^[A-Z][A-Z]$'", name="region_iso"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    # NULL until a person picks their business.
    place_id: Mapped[str | None] = mapped_column(String(300))
    keywords: Mapped[list[str]] = mapped_column(ARRAY(String(80)), default=list)
    size: Mapped[int] = mapped_column(SmallInteger, default=7)
    spacing_m: Mapped[int] = mapped_column(Integer, default=1_000)
    region: Mapped[str] = mapped_column(String(2), default="IN")
    language: Mapped[str] = mapped_column(String(10), default="en")
    updated_by: Mapped[UUID]


class MapGridCheck(IdMixin, TimestampMixin, Base):
    __tablename__ = "map_grid_check"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "data_realm", "keyword_key", "checked_on"),
        ForeignKeyConstraint(["requested_by"], ["app_user.id"]),
        CheckConstraint(_in("status", CHECK_STATUSES), name="status_valid"),
        CheckConstraint("(status = 'done') = (finished_at IS NOT NULL)", name="done_has_time"),
        CheckConstraint(f"size IN {SIZES}", name="size_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_map_grid_check_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    keyword: Mapped[str] = mapped_column(String(80))
    # The word folded (case, spaces), so one word is checked once a day.
    keyword_key: Mapped[str] = mapped_column(String(80))
    checked_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10))
    place_id: Mapped[str] = mapped_column(String(300))
    size: Mapped[int] = mapped_column(SmallInteger)
    spacing_m: Mapped[int] = mapped_column(Integer)
    region: Mapped[str] = mapped_column(String(2))
    language: Mapped[str] = mapped_column(String(10))
    # Why the check stopped early, when it did (for example the key was refused).
    reason: Mapped[str | None] = mapped_column(String(300))
    requested_by: Mapped[UUID]
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))


class MapGridPoint(IdMixin, TimestampMixin, Base):
    __tablename__ = "map_grid_point"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("check_id", "row", "col"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "check_id"],
            ["map_grid_check.organization_id", "map_grid_check.brand_id", "map_grid_check.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("status", POINT_STATUSES), name="status_valid"),
        CheckConstraint("row >= 0 AND col >= 0", name="cell_valid"),
        CheckConstraint("position IS NULL OR position >= 1", name="position_valid"),
        CheckConstraint(
            "status <> 'ranked' OR (seen IS NOT NULL AND (position IS NULL OR position <= seen))",
            name="ranked_has_facts",
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="says_why"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_map_grid_point_check", "check_id", "row", "col"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    check_id: Mapped[UUID]
    row: Mapped[int] = mapped_column(SmallInteger)
    col: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(10))
    # 1 is first. NULL when ranked means not among the ``seen`` places Google returned.
    position: Mapped[int | None] = mapped_column(SmallInteger)
    seen: Mapped[int | None] = mapped_column(SmallInteger)
    top_place_ids: Mapped[list[str]] = mapped_column(ARRAY(String(300)), default=list)
    reason: Mapped[str | None] = mapped_column(String(300))
    ranked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
