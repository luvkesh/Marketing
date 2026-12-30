"""Creative production (P4): the asset library (backlog 4.3.1) and content briefs (4.1.1).

An asset (``creative_asset``) is what people name and search: a product photo, the logo, a
template. Each upload, render or generation is an immutable version (``asset_version``)
with the bytes' SHA-256, a perceptual hash for images, dimensions, origin and, for
generated versions, the provider, model, inputs hash and cost. A brand never stores the
same bytes twice: a second upload of them ends as ``duplicate`` naming the version that has
them.

A content brief (``content_brief``) says what one calendar entry's content must do: its
objective and KPI, audience, channel and format, key messages, the approved claims it may
use, the call to action and the due date. Briefs are versioned; an approved version is
read-only and the database refuses changes to it.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

ASSET_KINDS = ("image", "logo", "video", "template", "audio")
ASSET_STATUSES = ("active", "archived")
# "stock": copied from a free stock library (backlog 4.3.4), its licence recorded with it.
VERSION_ORIGINS = ("uploaded", "generated", "rendered", "stock")
VERSION_STATUSES = (
    "awaiting_upload",  # presigned upload issued, bytes not confirmed yet
    "verifying",  # size, type, malware, hash and image checks running
    "stored",  # verified bytes kept in object storage
    "duplicate",  # the brand already has these bytes (duplicate_of_id); object deleted
    "rejected",  # failed a check (reason in status_reason); object deleted
    "quarantined",  # malware found; object deleted
    "failed",  # a check could not run (scanner down); retry with /complete
)
KEPT_VERSION = ("stored",)
SCAN_STATUSES = ("pending", "clean", "infected", "not_scanned")
ACTOR_TYPES = ("user", "agent", "system")
MAX_TAGS = 20


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class CreativeAsset(IdMixin, TimestampMixin, Base):
    __tablename__ = "creative_asset"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("kind", ASSET_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", ASSET_STATUSES), name="status_valid"),
        CheckConstraint(_in("created_by_type", ACTOR_TYPES), name="actor_valid"),
        CheckConstraint(f"cardinality(tags) <= {MAX_TAGS}", name="tags_limited"),
        CheckConstraint("data_realm IN ('live', 'demo')", name="realm_valid"),
        Index("ix_creative_asset_brand", "brand_id", "created_at"),
        Index("ix_creative_asset_tags", "tags", postgresql_using="gin"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(String(200))
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list)
    status: Mapped[str] = mapped_column(String(10), default="active")
    data_realm: Mapped[str] = mapped_column(String(10), default="live")
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]


class AssetVersion(IdMixin, Base):
    """One version's bytes and what is known about them. Versions are never deleted by the
    app; only verification moves their status."""

    __tablename__ = "asset_version"
    __table_args__ = (
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("asset_id", "version"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "duplicate_of_id"],
            ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
        ),
        CheckConstraint(_in("status", VERSION_STATUSES), name="status_valid"),
        CheckConstraint(_in("origin", VERSION_ORIGINS), name="origin_valid"),
        CheckConstraint(_in("scan_status", SCAN_STATUSES), name="scan_valid"),
        CheckConstraint(_in("created_by_type", ACTOR_TYPES), name="actor_valid"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint(
            "status <> 'stored' OR (sha256 IS NOT NULL AND detected_type IS NOT NULL)",
            name="stored_is_hashed",
        ),
        CheckConstraint(
            "(status = 'duplicate') = (duplicate_of_id IS NOT NULL)", name="duplicate_names_it"
        ),
        CheckConstraint(
            "status NOT IN ('rejected', 'quarantined', 'failed') OR status_reason IS NOT NULL",
            name="refusal_has_reason",
        ),
        CheckConstraint("cost_nanos IS NULL OR cost_nanos >= 0", name="cost_not_negative"),
        CheckConstraint(
            "origin <> 'generated' OR generation IS NOT NULL", name="generated_says_how"
        ),
        # The same bytes are kept once per brand.
        Index(
            "uq_asset_version_brand_sha256",
            "brand_id",
            "sha256",
            unique=True,
            postgresql_where=text("status = 'stored'"),
        ),
        Index("ix_asset_version_brand_phash", "brand_id", "phash"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    asset_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    origin: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20))
    status_reason: Mapped[str | None] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(255))
    declared_type: Mapped[str] = mapped_column(String(100))
    detected_type: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str] = mapped_column(String(300))
    editable_source_storage_key: Mapped[str | None] = mapped_column(String(300))
    sha256: Mapped[str | None] = mapped_column(String(64))
    # A 64-bit difference hash of the image (16 hex digits): near-identical images differ
    # in a few bits.
    phash: Mapped[str | None] = mapped_column(String(16))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    duplicate_of_id: Mapped[UUID | None]
    # Versions of the brand whose images look almost the same (stored ones only).
    similar_to: Mapped[list[str]] = mapped_column(JSONB, default=list)
    generation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    cost_nanos: Mapped[int | None] = mapped_column(BigInteger)
    scan_status: Mapped[str] = mapped_column(String(20), default="pending")
    scan_engine: Mapped[str | None] = mapped_column(String(50))
    scan_signature: Mapped[str | None] = mapped_column(String(200))
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


LICENCE_BASES = (
    "owned",  # made by or for the brand, which holds the rights
    "licensed",  # a third party's work used under its terms (stock, agency, creator)
    "generated",  # made by a generation provider, under its terms
    "public_domain",
)


class AssetLicense(IdMixin, Base):
    """The terms an asset is used under (backlog 4.3.1). Licences are never changed: a new
    one replaces the asset's current licence, and the history stays."""

    __tablename__ = "asset_license"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("basis", LICENCE_BASES), name="basis_valid"),
        CheckConstraint(_in("created_by_type", ACTOR_TYPES), name="actor_valid"),
        CheckConstraint(
            "basis NOT IN ('licensed', 'generated') OR licensor IS NOT NULL",
            name="licensed_names_licensor",
        ),
        CheckConstraint("basis <> 'licensed' OR terms IS NOT NULL", name="licensed_has_terms"),
        CheckConstraint(
            "expires_on IS NULL OR starts_on IS NULL OR expires_on >= starts_on",
            name="dates_ordered",
        ),
        Index("ix_asset_license_asset", "asset_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    asset_id: Mapped[UUID]
    basis: Mapped[str] = mapped_column(String(15))
    licensor: Mapped[str | None] = mapped_column(String(200))
    terms: Mapped[str | None] = mapped_column(String(4000))
    scope: Mapped[str | None] = mapped_column(String(1000))
    source_url: Mapped[str | None] = mapped_column(String(2000))
    reference: Mapped[str | None] = mapped_column(String(200))
    starts_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


BRIEF_STATUSES = ("draft", "in_review", "approved", "rejected", "superseded")
BRIEF_CREATORS = ("user", "agent")
MAX_KEY_MESSAGES = 5
MAX_BRIEF_CLAIMS = 20
MAX_BRIEF_INSPIRATIONS = 5


class ContentBrief(IdMixin, TimestampMixin, Base):
    """One version of the brief for a calendar entry (backlog 4.1.1). The objective, KPI,
    channel and format are the entry's when the version is written."""

    __tablename__ = "content_brief"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("calendar_entry_id", "version"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "objective_id"],
            ["business_objective.organization_id", "business_objective.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "audience_segment_id"],
            ["audience_segment.organization_id", "audience_segment.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "based_on_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
        ),
        CheckConstraint(_in("status", BRIEF_STATUSES), name="status_valid"),
        CheckConstraint(_in("created_by_type", BRIEF_CREATORS), name="creator_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            f"cardinality(key_messages) <= {MAX_KEY_MESSAGES}", name="key_messages_limited"
        ),
        CheckConstraint(f"cardinality(claim_ids) <= {MAX_BRIEF_CLAIMS}", name="claims_limited"),
        CheckConstraint(
            f"cardinality(inspiration_ids) <= {MAX_BRIEF_INSPIRATIONS}",
            name="inspirations_limited",
        ),
        CheckConstraint(
            "status IN ('draft') OR cardinality(key_messages) >= 1",
            name="reviewed_has_messages",
        ),
        CheckConstraint(
            "(status IN ('approved', 'rejected', 'superseded')) = (decided_at IS NOT NULL)",
            name="decided_has_time",
        ),
        CheckConstraint(
            "status <> 'rejected' OR decision_note IS NOT NULL", name="rejected_says_why"
        ),
        CheckConstraint(
            "(status = 'superseded') = (superseded_at IS NOT NULL)", name="superseded_has_time"
        ),
        # One version being written or reviewed, and one approved, per calendar entry.
        Index(
            "uq_content_brief_open",
            "calendar_entry_id",
            unique=True,
            postgresql_where="status IN ('draft', 'in_review')",
        ),
        Index(
            "uq_content_brief_approved",
            "calendar_entry_id",
            unique=True,
            postgresql_where="status = 'approved'",
        ),
        Index("ix_content_brief_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    calendar_entry_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="draft")
    objective_id: Mapped[UUID]
    kpi_key: Mapped[str] = mapped_column(String(60))
    channel: Mapped[str] = mapped_column(String(30))
    format: Mapped[str] = mapped_column(String(30))
    topic: Mapped[str] = mapped_column(String(300))
    audience_segment_id: Mapped[UUID | None]
    key_messages: Mapped[list[str]] = mapped_column(ARRAY(Text))
    # The brand's approved claims the content may use (checked by the service; no FK on arrays).
    claim_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid))
    # The brand's inspirations the content must cover (``mos.creative.inspirations``).
    inspiration_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid), default=list, server_default=text("'{}'")
    )
    cta: Mapped[str | None] = mapped_column(String(200))
    due_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    data_realm: Mapped[str] = mapped_column(String(10))
    based_on_id: Mapped[UUID | None]
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by_id: Mapped[UUID | None]
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by_id: Mapped[UUID | None]
    decision_note: Mapped[str | None] = mapped_column(Text)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_by_id: Mapped[UUID | None]


MASTER_STATUSES = ("draft", "in_qa", "approved", "rejected", "superseded")
MAX_MASTER_CLAIMS = MAX_BRIEF_CLAIMS


class MasterContent(IdMixin, TimestampMixin, Base):
    """One version of the channel-neutral content for an approved brief (backlog 4.1.2).
    Versions never change their content: a change is a new version, which supersedes the
    draft it starts from. Every version names its author, a person or an agent run."""

    __tablename__ = "master_content"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brief_id", "version"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "based_on_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        CheckConstraint(_in("status", MASTER_STATUSES), name="status_valid"),
        CheckConstraint(_in("author_type", BRIEF_CREATORS), name="author_valid"),
        CheckConstraint(
            "(author_type = 'user') = (author_user_id IS NOT NULL)"
            " AND (author_type = 'agent') = (agent_execution_id IS NOT NULL)",
            name="names_its_author",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(f"cardinality(claim_ids) <= {MAX_MASTER_CLAIMS}", name="claims_limited"),
        CheckConstraint(
            "(status IN ('approved', 'rejected')) = (decided_at IS NOT NULL)"
            " OR status = 'superseded'",
            name="decided_has_time",
        ),
        CheckConstraint(
            "status <> 'rejected' OR decision_note IS NOT NULL", name="rejected_says_why"
        ),
        CheckConstraint(
            "(status = 'superseded') = (superseded_at IS NOT NULL)", name="superseded_has_time"
        ),
        # One version being written or checked, and one approved, per brief.
        Index(
            "uq_master_content_open",
            "brief_id",
            unique=True,
            postgresql_where="status IN ('draft', 'in_qa')",
        ),
        Index(
            "uq_master_content_approved",
            "brief_id",
            unique=True,
            postgresql_where="status = 'approved'",
        ),
        Index("ix_master_content_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    brief_id: Mapped[UUID]
    calendar_entry_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="draft")
    concept: Mapped[str] = mapped_column(String(2000))
    headline: Mapped[str] = mapped_column(String(200))
    core_message: Mapped[str] = mapped_column(String(1000))
    body: Mapped[str] = mapped_column(String(20000))
    # A subset of the brief's claims (checked by the service; no FK on arrays).
    claim_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid))
    cta: Mapped[str | None] = mapped_column(String(200))
    audience_segment_id: Mapped[UUID | None]
    data_realm: Mapped[str] = mapped_column(String(10))
    based_on_id: Mapped[UUID | None]
    author_type: Mapped[str] = mapped_column(String(10))
    author_user_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by_id: Mapped[UUID | None]
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by_id: Mapped[UUID | None]
    decision_note: Mapped[str | None] = mapped_column(Text)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_by_id: Mapped[UUID | None]


ADAPTATION_MODES = ("reuse", "minor", "convert", "redevelop", "original")
MAX_ADAPTATION_ASSETS = 20


class ChannelAdaptation(IdMixin, TimestampMixin, Base):
    """One version of approved master content adapted to a channel format (backlog 4.2.2):
    its copy by field (``mos.creative.formats``: one text, or a list for tags, buttons and
    thread posts) and the asset versions it shows, in order. Within the format's limits
    when written; versions never change their content, and name their author."""

    __tablename__ = "channel_adaptation"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brief_id", "channel", "format", "version"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "master_content_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "based_on_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        CheckConstraint(_in("status", MASTER_STATUSES), name="status_valid"),
        CheckConstraint(_in("mode", ADAPTATION_MODES), name="mode_valid"),
        CheckConstraint(_in("author_type", BRIEF_CREATORS), name="author_valid"),
        CheckConstraint(
            "(author_type = 'user') = (author_user_id IS NOT NULL)"
            " AND (author_type = 'agent') = (agent_execution_id IS NOT NULL)",
            name="names_its_author",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("jsonb_typeof(copy) = 'object'", name="copy_by_field"),
        CheckConstraint(
            f"cardinality(asset_version_ids) <= {MAX_ADAPTATION_ASSETS}", name="assets_limited"
        ),
        CheckConstraint(
            "(status IN ('approved', 'rejected')) = (decided_at IS NOT NULL)"
            " OR status = 'superseded'",
            name="decided_has_time",
        ),
        CheckConstraint(
            "status <> 'rejected' OR decision_note IS NOT NULL", name="rejected_says_why"
        ),
        CheckConstraint(
            "(status = 'superseded') = (superseded_at IS NOT NULL)", name="superseded_has_time"
        ),
        # One version being written or checked, and one approved, per brief and format.
        Index(
            "uq_channel_adaptation_open",
            "brief_id",
            "channel",
            "format",
            unique=True,
            postgresql_where="status IN ('draft', 'in_qa')",
        ),
        Index(
            "uq_channel_adaptation_approved",
            "brief_id",
            "channel",
            "format",
            unique=True,
            postgresql_where="status = 'approved'",
        ),
        Index("ix_channel_adaptation_master", "master_content_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    master_content_id: Mapped[UUID]
    brief_id: Mapped[UUID]
    calendar_entry_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(20))
    format: Mapped[str] = mapped_column(String(30))
    mode: Mapped[str] = mapped_column(String(10))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="draft")
    # {field: text} or {field: [text, ...]} for tags, buttons and thread posts.
    copy: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Stored asset versions of the brand (checked by the service; no FK on arrays).
    asset_version_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid))
    data_realm: Mapped[str] = mapped_column(String(10))
    based_on_id: Mapped[UUID | None]
    author_type: Mapped[str] = mapped_column(String(10))
    author_user_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by_id: Mapped[UUID | None]
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by_id: Mapped[UUID | None]
    decision_note: Mapped[str | None] = mapped_column(Text)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_by_id: Mapped[UUID | None]


QA_SUBJECTS = ("content_brief", "master_content", "channel_adaptation")
QA_STAGES = ("brief", "draft", "final", "pre_publish")
QA_OUTCOMES = ("passed", "failed")


class QaReview(IdMixin, Base):
    """One run of the deterministic checks on one version of a brief, master content or a
    channel adaptation (backlog 4.4.1), or an AI review of one (stage ``final``, 4.4.2).
    ``checks`` holds each check's key, version, outcome and findings; a finding names the
    field and the rule. Append-only."""

    __tablename__ = "qa_review"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "content_brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "master_content_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "channel_adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        CheckConstraint(_in("subject_type", QA_SUBJECTS), name="subject_valid"),
        CheckConstraint(
            "(subject_type = 'content_brief') = (content_brief_id IS NOT NULL)"
            " AND (subject_type = 'master_content') = (master_content_id IS NOT NULL)"
            " AND (subject_type = 'channel_adaptation') = (channel_adaptation_id IS NOT NULL)",
            name="names_its_subject",
        ),
        CheckConstraint(_in("stage", QA_STAGES), name="stage_valid"),
        CheckConstraint(_in("outcome", QA_OUTCOMES), name="outcome_valid"),
        CheckConstraint(_in("requested_by_type", ACTOR_TYPES), name="requester_valid"),
        CheckConstraint("jsonb_typeof(checks) = 'array'", name="checks_listed"),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        CheckConstraint(
            "(stage = 'final') = (agent_execution_id IS NOT NULL)", name="ai_review_names_its_run"
        ),
        Index(
            "uq_qa_review_agent_execution",
            "agent_execution_id",
            unique=True,
            postgresql_where=text("agent_execution_id IS NOT NULL"),
        ),
        Index("ix_qa_review_brief", "content_brief_id", "created_at"),
        Index("ix_qa_review_master", "master_content_id", "created_at"),
        Index("ix_qa_review_adaptation", "channel_adaptation_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    subject_type: Mapped[str] = mapped_column(String(20))
    content_brief_id: Mapped[UUID | None]
    master_content_id: Mapped[UUID | None]
    channel_adaptation_id: Mapped[UUID | None]
    stage: Mapped[str] = mapped_column(String(12))
    outcome: Mapped[str] = mapped_column(String(10))
    # [{check, version, outcome, findings: [{field, rule, excerpt}]}] (mos.creative.checks).
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # The checks that ran, as "key@version", sorted.
    check_versions: Mapped[list[str]] = mapped_column(ARRAY(String(60)))
    requested_by_type: Mapped[str] = mapped_column(String(10))
    requested_by_id: Mapped[UUID | None]
    # An AI review (stage final): the reviewing agent's run (backlog 4.4.2).
    agent_execution_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


PRODUCTION_STATUSES = (
    "requested",  # a person asked; the workflow has not started
    "writing",  # the copywriter is writing a version (one cycle each)
    "reviewing",  # the version passed its checks; the Brand Guardian is reading it
    "ready",  # checks and AI review passed; the version waits in QA for a person
    "escalated",  # the third cycle failed; a person takes over the last version
    "failed",  # the workflow or an agent could not go on (reason)
)
OPEN_PRODUCTION = ("requested", "writing", "reviewing")
MAX_PRODUCTION_CYCLES = 3


class ContentProduction(IdMixin, TimestampMixin, Base):
    """One run of the ``ContentProduction`` workflow for an approved brief (backlog 4.1.4):
    the copywriter writes master content, the QA checks and the Brand Guardian review it,
    and a failed cycle becomes a revision until the third, which goes to a person. One open
    per brief."""

    __tablename__ = "content_production"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "master_content_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("status", PRODUCTION_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(f"cycles BETWEEN 0 AND {MAX_PRODUCTION_CYCLES}", name="cycles_range"),
        CheckConstraint(
            "(status IN ('ready', 'escalated', 'failed')) = (finished_at IS NOT NULL)",
            name="finished_when_closed",
        ),
        Index(
            "uq_content_production_open",
            "brief_id",
            unique=True,
            postgresql_where=text("status IN ('requested', 'writing', 'reviewing')"),
        ),
        Index("ix_content_production_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    brief_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    # Versions written so far; each is one cycle of writing, checks and review.
    cycles: Mapped[int] = mapped_column(Integer, default=0)
    # The newest version the copywriter wrote.
    master_content_id: Mapped[UUID | None]
    # Why it escalated or failed, for the person who takes over.
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


TARGET_STATES = ("pending", "reviewing", "passed")
MAX_PRODUCTION_TARGETS = 10


class AdaptationProduction(IdMixin, TimestampMixin, Base):
    """One run of the ``AdaptationProduction`` workflow for approved master content (backlog
    4.2.2): the social writer adapts it to each target format, the QA checks and the Brand
    Guardian review each adaptation, and failed targets are revised until the third cycle,
    which goes to a person. ``targets`` holds, per format, the asset versions to show, the
    newest adaptation written, its state (``pending``: to write, again with the problems
    found when they are listed; ``reviewing``: checks passed, the Brand Guardian is next;
    ``passed``) and the run that wrote it. One open per master content version."""

    __tablename__ = "adaptation_production"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "master_content_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("status", PRODUCTION_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(f"cycles BETWEEN 0 AND {MAX_PRODUCTION_CYCLES}", name="cycles_range"),
        CheckConstraint(
            "jsonb_typeof(targets) = 'array' AND jsonb_array_length(targets)"
            f" BETWEEN 1 AND {MAX_PRODUCTION_TARGETS}",
            name="targets_listed",
        ),
        CheckConstraint(
            "(status IN ('ready', 'escalated', 'failed')) = (finished_at IS NOT NULL)",
            name="finished_when_closed",
        ),
        Index(
            "uq_adaptation_production_open",
            "master_content_id",
            unique=True,
            postgresql_where=text("status IN ('requested', 'writing', 'reviewing')"),
        ),
        Index("ix_adaptation_production_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    master_content_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    cycles: Mapped[int] = mapped_column(Integer, default=0)
    # [{channel, format, asset_version_ids, adaptation_id, state, problems, attempt,
    #   execution_id, note}]
    targets: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PhotoPost(IdMixin, TimestampMixin, Base):
    """A post planned for one picture (backlog S.4): the calendar entry that plans it and
    the stored picture it shows. Its stage is read from the rows it leads to (brief, master
    content, adaptation), never stored, so it cannot drift from them
    (``mos.creative.photo_posts``). One per entry; a picture can have several posts."""

    __tablename__ = "photo_post"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_version_id"],
            ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        UniqueConstraint("calendar_entry_id"),
        Index("ix_photo_post_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    asset_version_id: Mapped[UUID]
    calendar_entry_id: Mapped[UUID]
    started_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    data_realm: Mapped[str] = mapped_column(String(10))


NOTE_SUBJECTS = ("master_content", "channel_adaptation")
NOTE_KINDS = ("comment", "suggestion")
NOTE_STATUSES = (
    "open",  # waits for the writer
    "applied",  # a newer version carries the change it asked for (applied_in_id)
    "answered",  # the writer replied instead of changing the text
    "dismissed",  # set aside by a person, or closed when the content was decided
)
NOTE_ACTORS = ("user", "agent", "system")
MAX_OPEN_NOTES = 50
MAX_NOTE_TEXT = 2000


class DraftNote(IdMixin, TimestampMixin, Base):
    """A reviewer's comment on a draft, or a suggested change to it: the exact passage of
    one field (``quote``) and the text to put in its place (``replacement``). A note belongs
    to the content it was written on, the brief's master content or one channel format of
    it, not to one version, so it stays open across versions until a version carries it
    (``applied``), the writer answers it or a person sets it aside. Versions keep their
    content fixed: applying a suggestion writes a new version."""

    __tablename__ = "draft_note"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
        ),
        CheckConstraint(_in("subject_type", NOTE_SUBJECTS), name="subject_valid"),
        CheckConstraint(
            "(subject_type = 'channel_adaptation') = (channel IS NOT NULL)"
            " AND (channel IS NULL) = (format IS NULL)",
            name="adaptation_names_its_format",
        ),
        CheckConstraint(_in("kind", NOTE_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", NOTE_STATUSES), name="status_valid"),
        CheckConstraint(
            "(kind = 'suggestion') = (replacement IS NOT NULL)"
            " AND (kind <> 'suggestion' OR quote IS NOT NULL)"
            " AND (kind <> 'comment' OR body IS NOT NULL)",
            name="says_what_it_asks",
        ),
        CheckConstraint(
            "(status = 'applied') = (applied_in_id IS NOT NULL)",
            name="applied_names_its_version",
        ),
        CheckConstraint("status <> 'answered' OR reply IS NOT NULL", name="answered_has_reply"),
        CheckConstraint(
            "(reply IS NULL) = (replied_at IS NULL)"
            " AND (reply IS NULL) = (replied_by_type IS NULL)",
            name="reply_names_its_writer",
        ),
        CheckConstraint(
            "(status IN ('applied', 'dismissed')) = (resolved_at IS NOT NULL)"
            " AND (resolved_at IS NULL) = (resolved_by_type IS NULL)",
            name="resolved_has_time",
        ),
        CheckConstraint(
            "replied_by_type IS NULL OR " + _in("replied_by_type", NOTE_ACTORS),
            name="replier_valid",
        ),
        CheckConstraint(
            "resolved_by_type IS NULL OR " + _in("resolved_by_type", NOTE_ACTORS),
            name="resolver_valid",
        ),
        Index("ix_draft_note_line", "brief_id", "subject_type", "channel", "format", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    subject_type: Mapped[str] = mapped_column(String(20))
    brief_id: Mapped[UUID]
    channel: Mapped[str | None] = mapped_column(String(20))
    format: Mapped[str | None] = mapped_column(String(30))
    # The version it was written on (master content or adaptation; no FK across the two).
    made_on_id: Mapped[UUID]
    made_on_version: Mapped[int] = mapped_column(Integer)
    # A field of the version: ``body``, ``caption``, or ``hashtags[2]`` for a list item.
    field: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(12))
    quote: Mapped[str | None] = mapped_column(Text)
    replacement: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="open")
    author_user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    reply: Mapped[str | None] = mapped_column(Text)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replied_by_type: Mapped[str | None] = mapped_column(String(10))
    # A person, or the agent run that answered.
    replied_by_id: Mapped[UUID | None]
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by_type: Mapped[str | None] = mapped_column(String(10))
    resolved_by_id: Mapped[UUID | None]
    # The version that carries an applied suggestion.
    applied_in_id: Mapped[UUID | None]


NOTE_RUN_STATUSES = (
    "requested",  # a person asked; the workflow has not started
    "working",  # the note editor is reading the notes
    "done",  # its answers were kept: a new version, replies, or both
    "failed",  # the workflow or the agent could not go on (reason); nothing changed
)
OPEN_NOTE_RUN = ("requested", "working")


class DraftNoteRun(IdMixin, TimestampMixin, Base):
    """One ask for the AI to handle the open notes on a draft (backlog R.1.3): the note
    editor accepts suggestions, changes passages for comments or answers them; its changes
    become a new version in its run's name, sent for checks. One open per content."""

    __tablename__ = "draft_note_run"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        CheckConstraint(_in("subject_type", NOTE_SUBJECTS), name="subject_valid"),
        CheckConstraint(
            "(subject_type = 'channel_adaptation') = (channel IS NOT NULL)"
            " AND (channel IS NULL) = (format IS NULL)",
            name="adaptation_names_its_format",
        ),
        CheckConstraint(_in("status", NOTE_RUN_STATUSES), name="status_valid"),
        CheckConstraint(
            "(status IN ('done', 'failed')) = (finished_at IS NOT NULL)", name="finished_has_time"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_says_why"),
        CheckConstraint("jsonb_typeof(outcome) = 'object'", name="outcome_by_note"),
        Index(
            "uq_draft_note_run_open",
            "brief_id",
            "subject_type",
            text("coalesce(channel, '')"),
            text("coalesce(format, '')"),
            unique=True,
            postgresql_where=text("status IN ('requested', 'working')"),
        ),
        Index("ix_draft_note_run_version", "version_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    subject_type: Mapped[str] = mapped_column(String(20))
    brief_id: Mapped[UUID]
    channel: Mapped[str | None] = mapped_column(String(20))
    format: Mapped[str | None] = mapped_column(String(30))
    # The draft it was asked on, and the notes open on it then (in the order given to the
    # agent, which names them n1, n2, ...).
    version_id: Mapped[UUID]
    note_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid))
    status: Mapped[str] = mapped_column(String(12), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    # The version written from its changes, when it changed anything.
    result_version_id: Mapped[UUID | None]
    # {note id: "applied" | "answered" | "left: <why>"}.
    outcome: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    reason: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


INSPIRATION_KINDS = ("picture", "link", "note")
INSPIRATION_SOURCES = ("competitor", "other_industry", "trend", "own", "other", "caught")
INSPIRATION_STATUSES = ("active", "removed")


class Inspiration(IdMixin, TimestampMixin, Base):
    """Something the brand's content should take after (``mos.creative.inspirations``): a
    link, a note or a picture kept in the media library, added by a person or picked from
    what the app caught (``caught_ref``, such as ``trend:<id>``)."""

    __tablename__ = "inspiration"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
        ),
        CheckConstraint(_in("kind", INSPIRATION_KINDS), name="kind_valid"),
        CheckConstraint(_in("source", INSPIRATION_SOURCES), name="source_valid"),
        CheckConstraint(_in("status", INSPIRATION_STATUSES), name="status_valid"),
        CheckConstraint("(kind = 'picture') = (asset_id IS NOT NULL)", name="picture_kept"),
        CheckConstraint("kind <> 'link' OR url IS NOT NULL", name="link_has_url"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_inspiration_brand", "brand_id", "created_at"),
        Index(
            "uq_inspiration_caught",
            "brand_id",
            "caught_ref",
            unique=True,
            postgresql_where=text("caught_ref IS NOT NULL AND status = 'active'"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    # What to take from it, in the person's words.
    note: Mapped[str | None] = mapped_column(String(1000))
    url: Mapped[str | None] = mapped_column(String(2000))
    asset_id: Mapped[UUID | None]
    caught_ref: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    data_realm: Mapped[str] = mapped_column(String(10))


class AutoPost(IdMixin, TimestampMixin, Base):
    """A post the AI team makes for one calendar entry (``mos.creative.auto_posts``), with
    the person who asked. Its stage is read from the rows it leads to, never stored."""

    __tablename__ = "auto_post"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        UniqueConstraint("calendar_entry_id"),
        Index("ix_auto_post_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    calendar_entry_id: Mapped[UUID]
    started_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    data_realm: Mapped[str] = mapped_column(String(10))
    # Written ahead (``mos.creative.ahead``): each next version is written while the one
    # before waits for its yes, and the AI picks the pictures.
    ahead: Mapped[bool] = mapped_column(default=False, server_default=text("false"))


QA_TEAM_RUN_STATUSES = (
    "requested",  # asked; the workflow has not started
    "working",  # the checks ran; the reviewers are reading the version
    "done",  # every reviewer that could read it has (outcome); nothing changed
    "failed",  # the workflow could not go on (reason)
)
OPEN_QA_TEAM_RUN = ("requested", "working")
QA_TEAM_TRIGGERS = ("asked", "sent_to_qa", "ai_notes")


class QaTeamRun(IdMixin, TimestampMixin, Base):
    """One review of a draft version by the QA team (backlog Q.1.3): the checks run again,
    then each reviewing agent named in ``reviewers`` (the Brand Guardian, the content
    critic) reads it in turn and its verdict is kept as an AI review of the version. A
    person asks, or it starts by itself when a person sends their own version to QA or the
    AI changes one for its notes. It never changes or decides on the version. One open per
    version."""

    __tablename__ = "qa_team_run"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("subject_type", NOTE_SUBJECTS), name="subject_valid"),
        CheckConstraint(_in("status", QA_TEAM_RUN_STATUSES), name="status_valid"),
        CheckConstraint(_in("trigger", QA_TEAM_TRIGGERS), name="trigger_valid"),
        CheckConstraint(
            "(status IN ('done', 'failed')) = (finished_at IS NOT NULL)", name="finished_has_time"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_says_why"),
        CheckConstraint("jsonb_typeof(outcome) = 'object'", name="outcome_by_reviewer"),
        CheckConstraint("cardinality(reviewers) >= 1", name="has_reviewers"),
        Index(
            "uq_qa_team_run_open",
            "version_id",
            unique=True,
            postgresql_where=text("status IN ('requested', 'working')"),
        ),
        Index("ix_qa_team_run_version", "version_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    subject_type: Mapped[str] = mapped_column(String(20))
    # The version reviewed (master content or adaptation; no FK across the two).
    version_id: Mapped[UUID]
    # The reviewing agents, in the order they read it.
    reviewers: Mapped[list[str]] = mapped_column(ARRAY(String(60)))
    # Why it was asked: a person asked, a person sent their own version to QA, or the AI
    # changed the version for its notes.
    trigger: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(12), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    # {agent id: {"outcome": "passed" | "failed" | "skipped", "review_id": ..., "why": ...}}
    # and "checks": "passed" | "failed".
    outcome: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    reason: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


PROMPT_PURPOSES = ("picture", "video", "post", "general")
PROMPT_REFINEMENT_STATUSES = (
    "requested",  # a person asked; the workflow has not started
    "working",  # the prompt writer is rewriting the words
    "done",  # the rewritten instruction is kept in ``prompt``
    "failed",  # the workflow or the agent could not go on (reason); nothing to use
)
OPEN_PROMPT_REFINEMENT = ("requested", "working")


class PromptRefinement(IdMixin, TimestampMixin, Base):
    """One "Refine" on a text box (owner, 2026-12-22): the prompt writer turns a person's own
    words into a clear instruction an AI can make a picture, a video or a post from. The
    person's words are kept as given; the answer is only offered back to the text box, where
    the person keeps or changes it. Nothing is made or sent from here."""

    __tablename__ = "prompt_refinement"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("purpose", PROMPT_PURPOSES), name="purpose_valid"),
        CheckConstraint(_in("status", PROMPT_REFINEMENT_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "status <> 'done' OR (prompt IS NOT NULL AND agent_execution_id IS NOT NULL)",
            name="done_has_prompt",
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_says_why"),
        CheckConstraint(
            "(status IN ('done', 'failed')) = (finished_at IS NOT NULL)", name="finished_has_time"
        ),
        CheckConstraint("max_length BETWEEN 20 AND 4000", name="max_length_valid"),
        Index("ix_prompt_refinement_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    purpose: Mapped[str] = mapped_column(String(10))
    # The person's words, and what else the text box knows (links, how many files).
    words: Mapped[str] = mapped_column(Text)
    links: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    pictures: Mapped[int] = mapped_column(Integer, default=0)
    videos: Mapped[int] = mapped_column(Integer, default=0)
    max_length: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    prompt: Mapped[str | None] = mapped_column(Text)
    # In a sentence, what the writer changed and anything the person should still add.
    said: Mapped[str | None] = mapped_column(String(500))
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
