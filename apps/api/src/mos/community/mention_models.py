"""Unlinked brand mentions (backlog 6.10.5): a thread found in a community the brand watches
that names the brand without linking to its sites, with an outreach draft for a person."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# open: found, the draft waits for a person. contacted: a person sent it themselves (the
# product never does). linked: the author added a link, as a person saw it. dismissed: not
# worth asking.
MENTION_STATUSES = ("open", "contacted", "linked", "dismissed")
MAX_EXCERPT = 400
MAX_DRAFT = 2_000
MAX_MENTION_NOTE = 1_000


class BrandMention(IdMixin, TimestampMixin, Base):
    """One found thread that names the brand (its name or a site's domain) and has no link to
    any of the brand's active sites in the text read. Kept once per thread. Nothing here
    sends anything: a person copies the draft, sends it where they choose and says so."""

    __tablename__ = "brand_mention"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("thread_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "thread_id"],
            [
                "community_thread.organization_id",
                "community_thread.brand_id",
                "community_thread.id",
            ],
        ),
        CheckConstraint(
            "status IN ('open', 'contacted', 'linked', 'dismissed')", name="status_valid"
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("link_url IS NULL OR link_url LIKE 'https://%'", name="link_https"),
        CheckConstraint(
            "(status = 'open') = (decided_by IS NULL AND decided_at IS NULL)",
            name="decision_by_person",
        ),
        Index("ix_brand_mention_brand_status", "brand_id", "status", "found_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    thread_id: Mapped[UUID]
    # What named the brand (``name:Aertrip``, ``domain:aertrip.com``) and the words around it.
    matched: Mapped[str] = mapped_column(String(300))
    excerpt: Mapped[str] = mapped_column(String(MAX_EXCERPT))
    # The brand's page the draft asks for a link to (its first active site), if any.
    link_url: Mapped[str | None] = mapped_column(String(300))
    draft: Mapped[str] = mapped_column(String(MAX_DRAFT))
    # The rule that found it and wrote the draft (``unlinked-mention@1``).
    rule: Mapped[str] = mapped_column(String(40))
    found_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    edited_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(10))
    note: Mapped[str | None] = mapped_column(String(MAX_MENTION_NOTE))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
