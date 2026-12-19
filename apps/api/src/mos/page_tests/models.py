"""What the landing page tester stores (growth backlog EG.3; DATABASE_SCHEMA.md).

- ``page_test``: a test of one live page of a brand's site (the original, a CMS page) against
  one to three variants. Its KPI is a conversion share from the registry (key events per
  session that began on the page), with the effect it must detect, alpha and power; the
  sessions each page needs come from the experiment design code (``mos.experiments.design``)
  and are stored with the design when it starts. Status draft → running → ended. Ending
  keeps the conclusion as it was read and, when a reviewer who did not create the test
  accepted a winner, the site change that copies the winner onto the original.
- ``page_test_variant``: one variant, a new page of the same site drafted as a site change;
  its public page must name the original as its canonical address before the test starts
  (Google's guidance on testing pages: no cloaking, canonical to the original). It is
  reviewed and published as any site change, through the Action Gateway; ending the test
  takes it off the site the same way.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any, Final
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

STATUSES: Final = ("draft", "running", "ended")
MAX_VARIANTS: Final = 3
MIN_DAYS: Final = 7
MAX_DAYS: Final = 90


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class PageTest(IdMixin, TimestampMixin, Base):
    __tablename__ = "page_test"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "winner_change_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
        ),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("kpi_version >= 1", name="kpi_version_positive"),
        CheckConstraint("baseline > 0 AND baseline < 100", name="baseline_range"),
        CheckConstraint("minimum_detectable_effect > 0", name="effect_positive"),
        CheckConstraint("alpha > 0 AND alpha < 0.5", name="alpha_range"),
        CheckConstraint("power >= 0.5 AND power < 1", name="power_range"),
        CheckConstraint(f"max_days BETWEEN {MIN_DAYS} AND {MAX_DAYS}", name="days_range"),
        CheckConstraint(
            "(status = 'draft') = (started_at IS NULL) AND (started_at IS NULL) = "
            "(started_by IS NULL) AND (started_at IS NULL) = (required_sessions IS NULL)",
            name="started_has_design",
        ),
        CheckConstraint(
            "(status = 'ended') = (ended_at IS NOT NULL) AND (ended_at IS NULL) = "
            "(ended_by IS NULL) AND (ended_at IS NULL) = (conclusion IS NULL)",
            name="ended_has_conclusion",
        ),
        CheckConstraint(
            "winner_variant_id IS NULL OR (status = 'ended' AND ended_by <> created_by)",
            name="winner_by_another",
        ),
        Index("ix_page_test_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(200))
    hypothesis: Mapped[str] = mapped_column(Text)
    # The original: the CMS's page, its path and its public address when the test was made.
    original_ref: Mapped[str] = mapped_column(String(200))
    original_kind: Mapped[str] = mapped_column(String(40))
    original_path: Mapped[str] = mapped_column(String(2000))
    original_url: Mapped[str] = mapped_column(String(2000))
    kpi_key: Mapped[str] = mapped_column(String(64))
    kpi_version: Mapped[int] = mapped_column(SmallInteger)
    # In percent (3 is 3 key events per 100 sessions); the effect is absolute, in points.
    baseline: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    minimum_detectable_effect: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    alpha: Mapped[Decimal] = mapped_column(Numeric(6, 5))
    power: Mapped[Decimal] = mapped_column(Numeric(6, 5))
    max_days: Mapped[int] = mapped_column(SmallInteger)
    # Set at start, from the design code over the number of pages then.
    required_sessions: Mapped[int | None] = mapped_column(Integer)
    sample_size_method: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(10), default="draft")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    # The results as they were read when it ended (``page-test@1``).
    conclusion: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    winner_variant_id: Mapped[UUID | None]
    # The site change that copies the winner onto the original (reviewed as any change).
    winner_change_id: Mapped[UUID | None]
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    data_realm: Mapped[str] = mapped_column(String(10), default="live")


class PageTestVariant(IdMixin, TimestampMixin, Base):
    __tablename__ = "page_test_variant"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "page_test_id"],
            ["page_test.organization_id", "page_test.brand_id", "page_test.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_change_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "removal_change_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
        ),
        UniqueConstraint("page_test_id", "position"),
        UniqueConstraint("page_test_id", "name"),
        UniqueConstraint("site_change_id"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(f"position BETWEEN 1 AND {MAX_VARIANTS}", name="position_range"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    page_test_id: Mapped[UUID] = mapped_column(index=True)
    position: Mapped[int] = mapped_column(SmallInteger)
    name: Mapped[str] = mapped_column(String(80))
    site_change_id: Mapped[UUID]
    # Its rollback, asked for when the test ended.
    removal_change_id: Mapped[UUID | None]
