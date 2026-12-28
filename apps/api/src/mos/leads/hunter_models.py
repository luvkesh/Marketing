"""Lead Hunter (owner, 2026-12-28): the people who already talk to the brand and show they
may buy, each kept once per brand as a ``lead`` with a stage, the signals that found it and
what a person learned when checking it.

Leads are found only among people who already engage with the brand (comments on its posts,
WhatsApp messages, sign-ups), never from strangers' details on the web. The stage is worked
out in code (``mos.leads.stages``) until a person sets it; then the person's stage stays.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# watching: engaged, nothing says they want to buy yet. checking: they asked about buying
# (price, booking, a sign-up); a person still has to find out what they need. ready: the
# checks say they need it soon and can pay. booked: a call or meeting is booked. won: they
# bought. lost: not a fit, or they said no.
STAGES = ("watching", "checking", "ready", "booked", "won", "lost")
# Who set the stage: the stage rule, or a person (whose stage the rule never changes).
STAGE_BY = ("rule", "person")
# When they want it, as a person (or later the AI) noted it.
TIMINGS = ("now", "this_month", "later", "unknown")
# Whether what they can spend fits what the brand sells.
BUDGETS = ("fits", "too_low", "unknown")
SIGNAL_KINDS = (
    "buying_words",
    "interest_words",
    "whatsapp_message",
    "form_signup",
    "double_opt_in",
    "reply_note",
    "person",
    # Notes from other modules about one of the brand's contacts (``note_contact_signal``).
    "quiz_completed",
    "ad_form",
    "ad_chat",
)
CONTACT_NOTE_KINDS = ("quiz_completed", "ad_form", "ad_chat")
# Where a signal was read: a comment or message row, a consent event, another module's note
# (First Hello after a reply), or a person adding the lead by hand.
SIGNAL_SOURCES = ("comment", "consent", "note", "person")
MAX_NOTE = 1_000
MAX_NEED = 500
MAX_EXCERPT = 300
MAX_FOLLOW_UP = 300


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Lead(IdMixin, TimestampMixin, Base):
    """One person who may buy, once per brand by ``person_ref``: ``contact:<id>`` for a
    contact (a WhatsApp sender, a sign-up), ``<channel>:<platform user id>`` for someone
    who commented on a post. Never an address: a contact's address stays on the contact."""

    __tablename__ = "lead"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "person_ref"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "first_publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
        ),
        CheckConstraint(_in("stage", STAGES), name="stage_valid"),
        CheckConstraint(_in("stage_by", STAGE_BY), name="stage_by_valid"),
        CheckConstraint(_in("timing", TIMINGS), name="timing_valid"),
        CheckConstraint(_in("budget", BUDGETS), name="budget_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "(stage_by = 'person') = (staged_by IS NOT NULL)", name="person_stage_has_person"
        ),
        CheckConstraint("signals >= 1", name="has_signal"),
        CheckConstraint("follow_up_note IS NULL OR follow_up_at IS NOT NULL", name="note_has_time"),
        # Follow-ups that are due, soonest first.
        Index(
            "ix_lead_follow_up",
            "organization_id",
            "brand_id",
            "follow_up_at",
            postgresql_where=sql_text("follow_up_at IS NOT NULL"),
        ),
        # The list by stage, newest signal first.
        Index(
            "ix_lead_stage",
            "organization_id",
            "brand_id",
            "stage",
            sql_text("last_signal_at DESC"),
            sql_text("id DESC"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    person_ref: Mapped[str] = mapped_column(String(240))
    contact_id: Mapped[UUID | None]
    # Where the first signal came from: the channel and the person's name there.
    channel: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(200))
    # The brand's post the first signal was on (the video or post that brought them).
    first_publication_id: Mapped[UUID | None]
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_signal_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    signals: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(10))
    stage_by: Mapped[str] = mapped_column(String(10))
    # The rule and why, or the person's note.
    stage_reason: Mapped[str] = mapped_column(String(MAX_NOTE))
    staged_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    staged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # What a person learned when checking them (validation).
    need: Mapped[str | None] = mapped_column(String(MAX_NEED))
    timing: Mapped[str] = mapped_column(String(12))
    budget: Mapped[str] = mapped_column(String(10))
    checked_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The team member who follows them up, when, and what to do (Lead Hunter part 2). The
    # owner (or everyone who manages contacts) is alerted once the time has come.
    owner_id: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_up_note: Mapped[str | None] = mapped_column(String(MAX_FOLLOW_UP))
    note: Mapped[str | None] = mapped_column(String(MAX_NOTE))
    data_realm: Mapped[str] = mapped_column(String(10))


class LeadSignal(IdMixin, Base):
    """One thing a lead did that counted, kept once per lead, kind and source row."""

    __tablename__ = "lead_signal"
    __table_args__ = (
        UniqueConstraint("lead_id", "kind", "source", "source_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "lead_id"],
            ["lead.organization_id", "lead.brand_id", "lead.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("kind", SIGNAL_KINDS), name="kind_valid"),
        CheckConstraint(_in("source", SIGNAL_SOURCES), name="source_valid"),
        Index("ix_lead_signal_lead", "lead_id", "at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    lead_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(10))
    # The comment, consent event or note's own id; a person's signal uses the lead's id.
    source_id: Mapped[UUID]
    publication_id: Mapped[UUID | None]
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The rule that counted it (``buying-signal@1``) and the words it matched.
    rule: Mapped[str] = mapped_column(String(40))
    matched: Mapped[list[str]] = mapped_column(
        ARRAY(String(60)), default=list, server_default=sql_text("'{}'")
    )
    # A short piece of what they wrote, for the person checking them.
    excerpt: Mapped[str | None] = mapped_column(String(MAX_EXCERPT))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()")
    )


class LeadHunt(IdMixin, Base):
    """One pass over the brand's new comments, messages and sign-ups. ``read_until`` is
    the newest row it read (by when the app stored it), where the next pass starts."""

    __tablename__ = "lead_hunt"
    __table_args__ = (
        brand_fk(),
        CheckConstraint("read >= 0 AND found >= 0 AND updated >= 0", name="counts"),
        Index("ix_lead_hunt_brand", "brand_id", sql_text("created_at DESC")),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    rule: Mapped[str] = mapped_column(String(40))
    read: Mapped[int] = mapped_column(Integer)
    found: Mapped[int] = mapped_column(Integer)
    updated: Mapped[int] = mapped_column(Integer)
    read_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()")
    )
