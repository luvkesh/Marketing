"""Brand safety rules and alerts (backlog H.7.1, H.7.3).

- ``brand_safety_rules``: versioned rules per brand: topics its ads must never appear next
  to, domains and apps to avoid, the brand's own handles and its names. Saving inserts a new
  version; the latest one applies, and every alert names the version it was found with.
- ``safety_alert``: one finding per brand, kind, platform and subject (a handle or, later, a
  publisher), so reading the same thing twice alerts once. A later scan updates when it was
  last seen and its evidence, never what a person decided.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

MAX_TOPICS = 500
MAX_DOMAINS = 1000
MAX_HANDLES = 50
MAX_NAMES = 20
KINDS = ("lookalike", "placement")
# new: nobody has looked. dismissed: not a problem. reported: a person reported it to the
# platform. blocked: the publisher is on the brand's block list (H.7.4).
STATUSES = ("new", "dismissed", "reported", "blocked")
MAX_SOURCES = 20


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class BrandSafetyRules(IdMixin, TimestampMixin, Base):
    __tablename__ = "brand_safety_rules"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            f"cardinality(avoid_topics) <= {MAX_TOPICS}"
            f" AND cardinality(avoid_domains) <= {MAX_DOMAINS}"
            f" AND cardinality(own_handles) <= {MAX_HANDLES}"
            f" AND cardinality(names) <= {MAX_NAMES}",
            name="list_sizes",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    avoid_topics: Mapped[list[str]] = mapped_column(ARRAY(String(100)))
    # Hostnames or app store ids, lowercase.
    avoid_domains: Mapped[list[str]] = mapped_column(ARRAY(String(253)))
    # The brand's own accounts, as "<platform>:<handle>" or a bare handle on every platform.
    own_handles: Mapped[list[str]] = mapped_column(ARRAY(String(120)))
    names: Mapped[list[str]] = mapped_column(ARRAY(String(100)))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class SafetyAlert(IdMixin, TimestampMixin, Base):
    __tablename__ = "safety_alert"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "kind", "platform", "subject_key", "data_realm"),
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint("(status = 'new') = (decided_at IS NULL)", name="decided_has_time"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            f"jsonb_typeof(sources) = 'array' AND jsonb_array_length(sources) <= {MAX_SOURCES}",
            name="sources_list",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(12))
    platform: Mapped[str] = mapped_column(String(40))
    # What was found as written (a handle, a publisher) and its matching key.
    subject: Mapped[str] = mapped_column(String(300))
    subject_key: Mapped[str] = mapped_column(String(300))
    # The rule (``lookalike@1``), why (``extra_words``) and the brand's name or handle it
    # looks like.
    rule: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(String(40))
    looks_like: Mapped[str] = mapped_column(String(120))
    rules_version: Mapped[int] = mapped_column(Integer)
    # Where it was seen: [{"type": "thread" | "comment", "id", "url"?}], newest last.
    sources: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=sql_text("'[]'::jsonb")
    )
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(500))
    data_realm: Mapped[str] = mapped_column(String(10))
