"""What the influencer finder stores (growth backlog EG.4; DATABASE_SCHEMA.md).

- ``creator``: one creator a brand looks at, once per platform and public handle: how it
  was found (a Creator Marketplace search, a person added it, it tagged the brand), the
  counts the platform returned at the last read (None where it returned none, never 0), the
  topics the search or the person gave, and the fit scored in code (``creator-fit@1``) with
  its parts. Status new → shortlisted / dismissed, contacted once a person sent a message.
- ``creator_outreach``: a message drafted in code for a person to send from their own
  account (the product never sends one: Instagram messages only answer people who wrote
  first). It names the ASCI label the post must carry. Status draft → sent (marked by the
  person who sent it) or dismissed.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any, Final
from uuid import UUID

from sqlalchemy import (
    BigInteger,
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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

PLATFORMS: Final = ("instagram", "youtube")
FOUND_BY: Final = ("search", "person", "tagged")
STATUSES: Final = ("new", "shortlisted", "contacted", "dismissed")
OUTREACH_STATUSES: Final = ("draft", "sent", "dismissed")
MAX_TOPICS: Final = 10
MAX_MESSAGE: Final = 2000


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Creator(IdMixin, TimestampMixin, Base):
    __tablename__ = "creator"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "platform", "handle"),
        CheckConstraint(_in("platform", PLATFORMS), name="platform_valid"),
        CheckConstraint(_in("found_by", FOUND_BY), name="found_by_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("fit_score IS NULL OR fit_score BETWEEN 0 AND 100", name="fit_score_range"),
        CheckConstraint(
            "(followers IS NULL OR followers >= 0) AND (media_count IS NULL OR media_count >= 0)"
            " AND (avg_likes IS NULL OR avg_likes >= 0) AND (avg_comments IS NULL OR"
            " avg_comments >= 0)",
            name="counts_not_negative",
        ),
        CheckConstraint(f"cardinality(topics) <= {MAX_TOPICS}", name="topics_bounded"),
        CheckConstraint(
            "audience_country IS NULL OR audience_country ~ '^[A-Z]{2}$'", name="country_iso"
        ),
        Index("ix_creator_brand_status", "brand_id", "status", "fit_score"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    platform: Mapped[str] = mapped_column(String(20))
    # The public handle, lower case, without the @.
    handle: Mapped[str] = mapped_column(String(100))
    display_name: Mapped[str] = mapped_column(String(200))
    bio: Mapped[str] = mapped_column(String(1000), default="")
    found_by: Mapped[str] = mapped_column(String(10))
    # What the brand looks for in this creator: the search's or the person's words.
    topics: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list)
    # The creator's own topics, as the platform's profile shows them.
    creator_topics: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list)
    followers: Mapped[int | None] = mapped_column(BigInteger)
    media_count: Mapped[int | None] = mapped_column(Integer)
    avg_likes: Mapped[int | None] = mapped_column(BigInteger)
    avg_comments: Mapped[int | None] = mapped_column(BigInteger)
    audience_country: Mapped[str | None] = mapped_column(String(2))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Percent of followers engaging per post; None when a count is missing (with reason).
    engagement_rate: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    fit_score: Mapped[int | None] = mapped_column(SmallInteger)
    fit_rule: Mapped[str] = mapped_column(String(40))
    fit_detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="new")
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    data_realm: Mapped[str] = mapped_column(String(10), default="live")


class CreatorOutreach(IdMixin, TimestampMixin, Base):
    __tablename__ = "creator_outreach"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "creator_id"],
            ["creator.organization_id", "creator.brand_id", "creator.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("status", OUTREACH_STATUSES), name="status_valid"),
        CheckConstraint(f"char_length(message) BETWEEN 1 AND {MAX_MESSAGE}", name="message_length"),
        CheckConstraint(
            "(status = 'sent') = (sent_by IS NOT NULL AND sent_at IS NOT NULL)",
            name="sent_by_a_person",
        ),
        Index("ix_creator_outreach_creator", "creator_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    creator_id: Mapped[UUID]
    message: Mapped[str] = mapped_column(Text)
    rule: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="draft")
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    edited_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    sent_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
