"""Publications (backlog 5.3.1): one approved channel adaptation going out to one account."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# awaiting_approval: the gateway asked for an approval before it can go out.
# scheduled: waiting for its time. publishing: the publish workflow has it.
# published: the platform's own read returned the post (constraint 9).
# unknown: a send whose outcome the platform never said and reading did not settle.
# held: stopped before sending (QA, policy, pause or sign-in), with the reason.
# awaiting_person / posted_by_person: assisted mode; a person posts it and gives its link.
STATUSES = (
    "awaiting_approval",
    "scheduled",
    "publishing",
    "published",
    "failed",
    "unknown",
    "held",
    "cancelled",
    "deleted",
    "awaiting_person",
    "posted_by_person",
)
OPEN = ("awaiting_approval", "scheduled", "publishing", "unknown", "held", "awaiting_person")
# A post is (or may be) live: never a second one for the same adaptation and account.
LIVE = (*OPEN, "published", "posted_by_person")
MODES = ("api", "assisted")
MAX_ATTEMPTS = 5


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Publication(IdMixin, TimestampMixin, Base):
    """An approved channel adaptation scheduled to one of the brand's accounts (or, in
    assisted mode, to be posted by a person). Its id is the idempotency key of every attempt
    to publish it, so one publication makes at most one post."""

    __tablename__ = "publication"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "idempotency_key"),
        # The target of brand-scoped references (community comments on the post).
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            [
                "calendar_entry.organization_id",
                "calendar_entry.brand_id",
                "calendar_entry.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(_in("mode", MODES), name="mode_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "mode = 'assisted' OR integration_account_id IS NOT NULL", name="api_has_account"
        ),
        CheckConstraint(
            "CASE WHEN mode = 'assisted'"
            " THEN status IN ('awaiting_person', 'posted_by_person', 'cancelled', 'deleted')"
            " ELSE status NOT IN ('awaiting_person', 'posted_by_person') END",
            name="status_fits_mode",
        ),
        CheckConstraint(
            "status <> 'published' OR (external_id IS NOT NULL AND verified_at IS NOT NULL)",
            name="published_is_verified",
        ),
        CheckConstraint("status <> 'posted_by_person' OR url IS NOT NULL", name="posted_has_link"),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="cancelled_has_time"
        ),
        CheckConstraint(f"attempts BETWEEN 0 AND {MAX_ATTEMPTS}", name="attempts_range"),
        CheckConstraint(
            "status NOT IN ('held', 'failed', 'unknown') OR reason IS NOT NULL", name="says_why"
        ),
        # One live publication per adaptation and account (or per adaptation, by a person).
        Index(
            "uq_publication_live",
            "adaptation_id",
            "integration_account_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text(_in("status", LIVE)),
        ),
        Index("ix_publication_brand_time", "brand_id", "scheduled_at"),
        Index("ix_publication_calendar_entry", "calendar_entry_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    adaptation_id: Mapped[UUID]
    # The adaptation's calendar entry (it never changes), so the calendar can show its posts.
    calendar_entry_id: Mapped[UUID]
    integration_account_id: Mapped[UUID | None]
    channel: Mapped[str] = mapped_column(String(30))
    format: Mapped[str] = mapped_column(String(30))
    mode: Mapped[str] = mapped_column(String(10))
    # Why a person posts it (assisted), as mos.publishing.capabilities said when scheduled.
    mode_reason: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    # The content sent, as approved: {format, copy, media: [{asset_version_id, sha256,
    # mime}]}. It is the payload of every attempt, so an approval binds to it.
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    # The newest attempt's gateway request.
    action_request_id: Mapped[UUID | None]
    external_id: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(String(1000))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    scheduled_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    posted_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    cancelled_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# A change to a published post (backlog 5.3.3): take it down, or update its text to a newer
# approved version of the same adaptation. queued: the change workflow has it.
# awaiting_approval: the gateway asked for an approval. unknown: the platform did not say
# and its read did not settle it; tried again (an edit or a delete can be sent twice).
# done: the platform's read shows the change. failed: stopped, with the reason.
CHANGE_KINDS = ("edit", "delete")
CHANGE_STATUSES = ("queued", "awaiting_approval", "unknown", "done", "failed")
CHANGE_OPEN = ("queued", "awaiting_approval", "unknown")
CHANGE_FINAL = ("done", "failed")
MAX_CHANGE_ATTEMPTS = 5


class PublicationChange(IdMixin, TimestampMixin, Base):
    """A person's request to edit or delete a post published by API, sent as
    ``content.edit_published`` or ``content.delete`` through the Action Gateway as that
    person. Its id is the idempotency key of every attempt. An edit only sends the copy of a
    newer approved version of the post's adaptation, so what is live is always approved."""

    __tablename__ = "publication_change"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "idempotency_key"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("kind", CHANGE_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", CHANGE_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "(kind = 'edit') = (adaptation_id IS NOT NULL AND copy IS NOT NULL)",
            name="edit_has_version",
        ),
        CheckConstraint("status <> 'done' OR verified_at IS NOT NULL", name="done_is_verified"),
        CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL", name="says_why"
        ),
        CheckConstraint(f"attempts BETWEEN 0 AND {MAX_CHANGE_ATTEMPTS}", name="attempts_range"),
        # One change at a time per post.
        Index(
            "uq_publication_change_open",
            "publication_id",
            unique=True,
            postgresql_where=text(_in("status", CHANGE_OPEN)),
        ),
        Index("ix_publication_change_publication", "publication_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    publication_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(10))
    # An edit: the newer approved adaptation version, and its copy as sent.
    adaptation_id: Mapped[UUID | None]
    copy: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    action_request_id: Mapped[UUID | None]
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))


HERO_STATUSES = ("ok", "unavailable")


class HeroScore(IdMixin, Base):
    """A verified post's hero score on one day (backlog 7.3.2), with every input it was
    computed from, so the score is computed again from this row alone
    (``mos.publishing.hero.score``). One per publication, scorer and day: scoring again
    that day replaces it."""

    __tablename__ = "hero_score"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
        ),
        UniqueConstraint("publication_id", "scorer", "as_of"),
        CheckConstraint(_in("status", HERO_STATUSES), name="status_valid"),
        CheckConstraint("(status = 'ok') = (score IS NOT NULL)", name="ok_has_score"),
        CheckConstraint("status = 'ok' OR reason IS NOT NULL", name="says_why"),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("coverage BETWEEN 0 AND 100", name="coverage_range"),
        CheckConstraint("NOT candidate OR status = 'ok'", name="candidate_is_scored"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("jsonb_typeof(inputs) = 'object'", name="inputs_object"),
        CheckConstraint("jsonb_typeof(components) = 'array'", name="components_listed"),
        Index("ix_hero_score_brand_day", "brand_id", "as_of"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    publication_id: Mapped[UUID]
    scorer: Mapped[str] = mapped_column(String(30))
    as_of: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12))
    score: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    # The share of the weights whose component had a value (missing is never zero).
    coverage: Mapped[int] = mapped_column(Integer)
    candidate: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str | None] = mapped_column(String(500))
    # What the score was computed from: the post's standings and checks (hero.score).
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Each component's key, weight, value or the reason it is missing.
    components: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    data_realm: Mapped[str] = mapped_column(String(10))
    computed_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class PostReuse(IdMixin, Base):
    """A new calendar entry and draft brief made from a post that went out (reuse what
    worked): which post, which entry and brief, who asked and when. Rows never change."""

    __tablename__ = "post_reuse"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
        ),
        UniqueConstraint("calendar_entry_id"),
        CheckConstraint("jsonb_typeof(left_out) = 'array'", name="left_out_listed"),
        Index("ix_post_reuse_publication", "publication_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    publication_id: Mapped[UUID]
    calendar_entry_id: Mapped[UUID]
    brief_id: Mapped[UUID]
    # What of the old brief and plan could not come along, in plain words, each with why.
    left_out: Mapped[list[str]] = mapped_column(JSONB)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
