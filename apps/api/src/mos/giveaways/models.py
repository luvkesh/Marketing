"""Lucky Draw: giveaways on one of the brand's posts, with a draw anyone can check.

A ``giveaway`` names a published post, the prize, when entries open and close, and the entry
rules (a word the comment must hold, how many people it must mention where the platform
allows asking for that, accounts left out). Its rules text is written when it is made and
never changes. So does ``seed_hash``: the SHA-256 of a secret made at the same moment, shown
on the giveaway's public record from the start. At the draw the qualifying comments are
frozen as ``giveaway_entry`` rows in a fixed order, and the secret is revealed: the winners
follow from the secret and the list of entries alone (``mos.giveaways.draw``), so anyone can
work them out again, and nobody could have chosen the secret to favour an entry it had not
seen. A ``giveaway_pick`` is one winner picked; a pick set aside (no reply in time, not
eligible) keeps its reason, and the next pick comes from the same secret, so every redraw is
on the record too.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

STATUSES = ("open", "drawn", "cancelled")
PICK_STATUSES = ("picked", "confirmed", "set_aside")
TAX_PAYERS = ("brand", "winner")
MAX_WINNERS = 10
MAX_EXCLUDED = 50


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Giveaway(IdMixin, TimestampMixin, Base):
    __tablename__ = "giveaway"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
        ),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(_in("tax_paid_by", TAX_PAYERS), name="tax_payer_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(f"winners BETWEEN 1 AND {MAX_WINNERS}", name="winners_range"),
        CheckConstraint("min_mentions BETWEEN 0 AND 3", name="mentions_range"),
        CheckConstraint("min_age BETWEEN 13 AND 25", name="age_range"),
        CheckConstraint("claim_days BETWEEN 1 AND 30", name="claim_days_range"),
        CheckConstraint("closes_at > opens_at", name="closes_after_opening"),
        CheckConstraint(
            "prize_value_minor IS NULL OR prize_value_minor >= 0", name="value_positive"
        ),
        CheckConstraint(f"cardinality(excluded) <= {MAX_EXCLUDED}", name="excluded_limit"),
        CheckConstraint(
            "seed_hash ~ '^[0-9a-f]+$' AND length(seed_hash) = 64", name="seed_hash_hex"
        ),
        CheckConstraint(
            "(status = 'drawn') = (drawn_at IS NOT NULL AND entries_hash IS NOT NULL)",
            name="drawn_complete",
        ),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL AND cancel_reason IS NOT NULL)",
            name="cancelled_complete",
        ),
        Index("ix_giveaway_brand", "organization_id", "brand_id", text("created_at DESC")),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(120))
    prize: Mapped[str] = mapped_column(String(300))
    # What the prize is worth (its market value), for the tax line; None when not given.
    prize_value_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    winners: Mapped[int] = mapped_column(SmallInteger)
    publication_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    post_ref: Mapped[str] = mapped_column(String(200))
    post_url: Mapped[str | None] = mapped_column(String(1000))
    opens_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(64))
    keyword: Mapped[str | None] = mapped_column(String(40))
    min_mentions: Mapped[int] = mapped_column(SmallInteger)
    # Accounts that cannot win (the brand's own, its staff), by handle as the comments show it.
    excluded: Mapped[list[str]] = mapped_column(
        ARRAY(String(200)), default=list, server_default=text("'{}'")
    )
    min_age: Mapped[int] = mapped_column(SmallInteger)
    residency: Mapped[str] = mapped_column(String(100))
    claim_days: Mapped[int] = mapped_column(SmallInteger)
    tax_paid_by: Mapped[str] = mapped_column(String(10))
    rules_text: Mapped[str] = mapped_column(String(6000))
    seed_hash: Mapped[str] = mapped_column(String(64))
    # The secret: never shown before the draw, on the public record after it.
    seed: Mapped[str] = mapped_column(String(64))
    entries_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10))
    drawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    drawn_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))


class GiveawayEntry(IdMixin, Base):
    """One qualifying comment, frozen at the draw. ``position`` is its place in the list the
    draw reads (1 first); ``entry_hash`` the SHA-256 of the platform's comment id."""

    __tablename__ = "giveaway_entry"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "giveaway_id"],
            ["giveaway.organization_id", "giveaway.brand_id", "giveaway.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("giveaway_id", "position"),
        UniqueConstraint("giveaway_id", "author_ref"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint("position >= 1", name="position_positive"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    giveaway_id: Mapped[UUID]
    position: Mapped[int] = mapped_column(Integer)
    comment_id: Mapped[UUID | None]
    platform_comment_id: Mapped[str] = mapped_column(String(200))
    entry_hash: Mapped[str] = mapped_column(String(64))
    author_ref: Mapped[str] = mapped_column(String(200))
    author_name: Mapped[str] = mapped_column(String(200))
    commented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class GiveawayPick(IdMixin, Base):
    __tablename__ = "giveaway_pick"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "giveaway_id"],
            ["giveaway.organization_id", "giveaway.brand_id", "giveaway.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "entry_id"],
            ["giveaway_entry.organization_id", "giveaway_entry.brand_id", "giveaway_entry.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("giveaway_id", "round"),
        UniqueConstraint("giveaway_id", "entry_id"),
        CheckConstraint(_in("status", PICK_STATUSES), name="status_valid"),
        CheckConstraint("round >= 1", name="round_positive"),
        CheckConstraint(
            "(status = 'set_aside') = (set_aside_reason IS NOT NULL)", name="set_aside_has_reason"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    giveaway_id: Mapped[UUID]
    # 1, 2, ... in the order picked; each round's number goes into its pick.
    round: Mapped[int] = mapped_column(Integer)
    entry_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10))
    set_aside_reason: Mapped[str | None] = mapped_column(String(300))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
