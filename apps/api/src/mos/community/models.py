"""Comments on the brand's posts (backlog 5.6.1), read from the platforms into an inbox."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# new: read, nobody has looked. escalated: a person must answer it (a rule matched, or a
# person said so). handled: answered or acted on elsewhere. dismissed: needs nothing.
STATUSES = ("new", "escalated", "handled", "dismissed")
CATEGORIES = ("question", "praise", "complaint", "spam", "escalate")
# Who put it in its category: a deterministic rule, an agent's suggestion or a person.
CATEGORIZED_BY = ("rule", "agent", "person")
MAX_TEXT = 10_000
CONFIDENCES = ("low", "medium", "high")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class CommunityComment(IdMixin, TimestampMixin, Base):
    """One comment on one of the brand's posts, as the platform reported it, with what the
    brand did about it. The platform's ids keep a comment read twice to one row."""

    __tablename__ = "community_comment"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("integration_account_id", "platform_comment_id"),
        # The target of brand-scoped references (the brand's replies to it).
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "sync_run_id"], ["sync_run.organization_id", "sync_run.id"]
        ),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(
            f"category IS NULL OR {_in('category', CATEGORIES)}", name="category_valid"
        ),
        CheckConstraint(
            f"(category IS NULL) = (categorized_by IS NULL) AND (categorized_by IS NULL OR "
            f"{_in('categorized_by', CATEGORIZED_BY)})",
            name="categorized_by_valid",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "status NOT IN ('handled', 'dismissed') OR decided_at IS NOT NULL",
            name="decision_has_time",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "triage_id"],
            [
                "community_triage.organization_id",
                "community_triage.brand_id",
                "community_triage.id",
            ],
        ),
        CheckConstraint(
            "(suggested_reply IS NULL AND suggestion_note IS NULL "
            "AND suggestion_confidence IS NULL) OR triage_id IS NOT NULL",
            name="suggestion_has_triage",
        ),
        CheckConstraint(
            f"suggestion_confidence IS NULL OR {_in('suggestion_confidence', CONFIDENCES)}",
            name="suggestion_confidence_valid",
        ),
        Index("ix_community_comment_brand_time", "brand_id", "commented_at"),
        # The list, newest first within each status (``service.listed``).
        Index(
            "ix_community_comment_status_time",
            "organization_id",
            "brand_id",
            "status",
            sql_text("commented_at DESC"),
            sql_text("id DESC"),
        ),
        # One author's messages (a WhatsApp contact's, for their timeline).
        Index("ix_community_comment_author", "brand_id", "author_ref", "commented_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    # The platform's id for the post it is on, and our publication of that post if any.
    post_ref: Mapped[str] = mapped_column(String(200))
    publication_id: Mapped[UUID | None]
    platform_comment_id: Mapped[str] = mapped_column(String(200))
    parent_ref: Mapped[str | None] = mapped_column(String(200))
    author_ref: Mapped[str] = mapped_column(String(200))
    author_name: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(String(MAX_TEXT))
    commented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The stored platform response it came from (measurement's sync run).
    sync_run_id: Mapped[UUID]
    data_realm: Mapped[str] = mapped_column(String(10))
    category: Mapped[str | None] = mapped_column(String(20))
    categorized_by: Mapped[str | None] = mapped_column(String(10))
    # The rule and the words that escalated it (``escalation_terms@1: refund``).
    escalated_because: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(1000))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The community manager's suggestion (backlog 5.6.1 part 2, 5.6.2 part 2): the request
    # that made it, why it chose the category, how sure it was, and a reply for a person to
    # edit and send. Agents never send replies.
    triage_id: Mapped[UUID | None]
    suggestion_note: Mapped[str | None] = mapped_column(String(500))
    suggestion_confidence: Mapped[str | None] = mapped_column(String(6))
    suggested_reply: Mapped[str | None] = mapped_column(String(MAX_TEXT))


# requested: waiting for the workflow. analysing: the agent is reading. answered: its
# suggestions were applied to the comments still waiting. failed: it could not answer.
TRIAGE_STATUSES = ("requested", "analysing", "answered", "failed")
OPEN_TRIAGE = ("requested", "analysing")
MAX_TRIAGE_COMMENTS = 50
# What a sorting covers: comments (and messages) on the brand's channels, or reviews of its
# listing and apps (First Hello on reviews, ``mos.reputation.first_hello``).
TRIAGE_KINDS = ("comments", "reviews")


class CommunityTriage(IdMixin, TimestampMixin, Base):
    """A person's request for the community manager agent to sort the new comments and
    suggest replies. The comments it covers are chosen when the person asks: new ones that
    nobody (no rule, agent or person) has categorized. Escalated comments are never sent to
    the agent. What it suggested for each comment is kept in ``results``."""

    __tablename__ = "community_triage"
    __table_args__ = (
        brand_fk(),
        # The target of the comments' brand-scoped reference to it.
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("status", TRIAGE_STATUSES), name="status_valid"),
        CheckConstraint(_in("kind", TRIAGE_KINDS), name="kind_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL", name="answered_has_run"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_has_reason"),
        CheckConstraint(
            f"cardinality(comment_ids) BETWEEN 1 AND {MAX_TRIAGE_COMMENTS}",
            name="comments_range",
        ),
        Index("ix_community_triage_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10))
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # Started by First Hello (``mos.community.first_hello``) when new comments came in, not
    # by a person pressing the button; ``requested_by`` is then the person who turned it on.
    auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # ``reviews``: First Hello asked about reviews, and ``comment_ids`` holds the reviews'
    # ids (``review.id``); its answer is applied by ``mos.reputation.first_hello``.
    kind: Mapped[str] = mapped_column(String(10), default="comments", server_default="comments")
    comment_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid()))
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    # One item per comment the agent answered: "comment_id", "category", "confidence",
    # "applied" (false when the comment had moved on or the suggestion was refused) and
    # "note" (why not, or what was dropped).
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# queued: waiting for the reply workflow. awaiting_approval: the gateway asked for an
# approval. sent: the platform's own read returned the reply. unknown: the platform never
# said and reading did not settle it. failed: refused (by the gateway or the platform).
REPLY_STATUSES = ("queued", "awaiting_approval", "sending", "sent", "unknown", "failed")
REPLY_FINAL = ("sent", "failed")
MAX_REPLY = 10_000
MAX_REPLY_ATTEMPTS = 5


class CommunityReply(IdMixin, TimestampMixin, Base):
    """The brand's reply to one comment, sent as ``community.reply`` through the Action
    Gateway as the person who asked for it. Its id is the idempotency key of every attempt,
    so one request makes at most one reply."""

    __tablename__ = "community_reply"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "idempotency_key"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "comment_id"],
            [
                "community_comment.organization_id",
                "community_comment.brand_id",
                "community_comment.id",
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
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("status", REPLY_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "status <> 'sent' OR (external_id IS NOT NULL AND verified_at IS NOT NULL)",
            name="sent_is_verified",
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL", name="says_why"
        ),
        CheckConstraint(f"attempts BETWEEN 0 AND {MAX_REPLY_ATTEMPTS}", name="attempts_range"),
        CheckConstraint("NOT holding OR requested_by_agent IS NOT NULL", name="holding_by_agent"),
        Index("ix_community_reply_comment", "comment_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    comment_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(String(MAX_REPLY))
    # The comment was escalated when the reply was asked for: a person wrote it.
    on_escalated: Mapped[bool]
    status: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    attempts: Mapped[int] = mapped_column(Integer)
    action_request_id: Mapped[UUID | None]
    external_id: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(String(1000))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # Set when the WhatsApp sales assistant asked for it (``<agent>@<version>``): the gateway
    # is asked in the agent's name, and ``requested_by`` is the person who had it on.
    requested_by_agent: Mapped[str | None] = mapped_column(String(80))
    # First Hello's holding message in a private chat: it tells the customer a person will
    # answer, so it never answers the message (the message still waits for that person).
    holding: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))


class CommunityChat(IdMixin, TimestampMixin, Base):
    """An Instagram or Messenger chat a person took over (``mos.community.messages``): no
    automatic reply goes into it until a person hands it back. One row per chat, kept when
    handed back (``taken_over_by`` empty), with who changed it last."""

    __tablename__ = "community_chat"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("integration_account_id", "channel", "chat_ref"),
        CheckConstraint("channel IN ('instagram_dm', 'messenger')", name="channel_valid"),
        CheckConstraint(
            "(taken_over_by IS NULL) = (taken_over_at IS NULL)", name="taken_over_whole"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    # The chat (the messages' ``post_ref``).
    chat_ref: Mapped[str] = mapped_column(String(200))
    taken_over_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    taken_over_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    changed_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


SOURCE_PLATFORMS = ("reddit", "discord", "stackexchange", "hackernews", "web")
SOURCE_STATUSES = ("active", "paused")
MAX_SOURCE_TERMS = 10
MAX_DAILY_REPLIES = 20


class CommunitySource(IdMixin, TimestampMixin, Base):
    """A community the brand watches beyond its own accounts (backlog 6.8.1): where to read
    (a subreddit, a server's channel, a site's tag, search terms) and the community's rules
    as a person entered them. The rules decide what may be posted there (6.8.4): no link
    where links are not allowed, never an AI-written reply where those are not allowed, and
    a routine reply at L4 only where brand replies are welcome, at most ``daily_reply_cap``
    a day. Its realm is its reader's: a twin reads only demo sources."""

    __tablename__ = "community_source"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "name"),
        CheckConstraint(_in("platform", SOURCE_PLATFORMS), name="platform_valid"),
        CheckConstraint(_in("status", SOURCE_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(f"cardinality(terms) <= {MAX_SOURCE_TERMS}", name="terms_limited"),
        CheckConstraint(f"daily_reply_cap BETWEEN 1 AND {MAX_DAILY_REPLIES}", name="cap_range"),
        # Stack Exchange bans AI-written answers.
        CheckConstraint(
            "platform <> 'stackexchange' OR NOT ai_replies_allowed", name="no_ai_on_stackexchange"
        ),
        Index("ix_community_source_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(120))
    platform: Mapped[str] = mapped_column(String(20))
    # The discovery reader it is read with (``mos.connectors.discovery``).
    reader: Mapped[str] = mapped_column(String(60))
    # What to read there: a subreddit, ``<server id>/<channel id>``, ``<site>/<tag>``, a
    # website to search; none where the platform has one place (Hacker News).
    place: Mapped[str | None] = mapped_column(String(200))
    terms: Mapped[list[str]] = mapped_column(
        ARRAY(String(100)), default=list, server_default=sql_text("'{}'")
    )
    # The community's rules, as a person entered them, and who entered them last.
    links_allowed: Mapped[bool]
    replies_welcome: Mapped[bool]
    ai_replies_allowed: Mapped[bool]
    rules_note: Mapped[str | None] = mapped_column(String(2000))
    daily_reply_cap: Mapped[int] = mapped_column(Integer)
    rules_set_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    rules_set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10))
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))


THREAD_STATUSES = ("new", "dismissed")
# asking: someone asks a question or for a recommendation about the brand's topics.
# discussing: it names them but asks nothing. unrelated: it names none of them.
INTENTS = ("asking", "discussing", "unrelated")
MAX_THREAD_TEXT = 20_000


class CommunityThread(IdMixin, TimestampMixin, Base):
    """A public thread found in a community the brand watches (backlog 6.8.2), kept once per
    source and platform id. Its relevance and intent are scored in code from the brand's
    topics (``score_rule``); reading it again updates its engagement and when it was seen,
    never what a person decided."""

    __tablename__ = "community_thread"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("source_id", "platform_ref"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "source_id"],
            [
                "community_source.organization_id",
                "community_source.brand_id",
                "community_source.id",
            ],
        ),
        CheckConstraint(_in("status", THREAD_STATUSES), name="status_valid"),
        CheckConstraint(_in("intent", INTENTS), name="intent_valid"),
        CheckConstraint("relevance BETWEEN 0 AND 100", name="relevance_range"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_community_thread_source_rank", "source_id", "relevance", "posted_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    source_id: Mapped[UUID]
    platform: Mapped[str] = mapped_column(String(20))
    platform_ref: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000))
    title: Mapped[str] = mapped_column(String(500))
    text: Mapped[str] = mapped_column(String(MAX_THREAD_TEXT))
    author_handle: Mapped[str] = mapped_column(String(200))
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # What the platform reported (``score``, ``comments``) at the last read; missing is
    # left out, never 0.
    engagement: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Where the text came from: the reader, or the page itself when robots.txt allowed
    # reading it; why not otherwise.
    page_read: Mapped[bool]
    page_note: Mapped[str | None] = mapped_column(String(300))
    relevance: Mapped[int] = mapped_column(Integer)
    intent: Mapped[str] = mapped_column(String(10))
    matched: Mapped[list[str]] = mapped_column(
        ARRAY(String(200)), default=list, server_default=sql_text("'{}'")
    )
    score_rule: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10))
    data_realm: Mapped[str] = mapped_column(String(10))


DRAFT_STATUSES = ("draft", "discarded", "used")
WRITERS = ("person", "agent")
MAX_DRAFT = 40_000


class CommunityDraft(IdMixin, TimestampMixin, Base):
    """A reply drafted for a found thread (backlog 6.8.3), by a person or the community
    writer agent, with the QA checks it last ran (``mos.community.reply_qa``). A person
    edits it; each edit runs the checks again. Posting it is 6.8.4."""

    __tablename__ = "community_draft"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "thread_id"],
            [
                "community_thread.organization_id",
                "community_thread.brand_id",
                "community_thread.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "source_id"],
            [
                "community_source.organization_id",
                "community_source.brand_id",
                "community_source.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        CheckConstraint(_in("status", DRAFT_STATUSES), name="status_valid"),
        CheckConstraint(_in("written_by", WRITERS), name="writer_valid"),
        CheckConstraint(
            "written_by <> 'agent' OR agent_execution_id IS NOT NULL", name="agent_has_run"
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_community_draft_thread", "thread_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    thread_id: Mapped[UUID]
    source_id: Mapped[UUID]
    text: Mapped[str] = mapped_column(String(MAX_DRAFT))
    claim_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid()), default=list, server_default=sql_text("'{}'")
    )
    # Who wrote the words: an agent's draft stays "agent" after a person edits it, so a
    # community that allows no AI-written replies never gets it (6.8.4).
    written_by: Mapped[str] = mapped_column(String(10))
    agent_execution_id: Mapped[UUID | None]
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    edited_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    # The QA checks' result: passed, the check versions run and their findings.
    qa_passed: Mapped[bool]
    qa: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    qa_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10))
    data_realm: Mapped[str] = mapped_column(String(10))


# How a reply gets there: by the platform's API through the Action Gateway, or a person
# posts it and pastes the link ("post it yourself").
EXTERNAL_MODES = ("api", "person")
# queued: approved, waiting to be posted. awaiting_approval: the gateway asked for an
# approval (an agent's request below L4, or not routine). posted: the platform's read
# returned it, or a person pasted where they posted it. awaiting_person: a person posts it
# and pastes the link. unknown: the platform never said. failed: refused (by the gateway,
# the platform or a person).
EXTERNAL_STATUSES = (
    "queued",
    "awaiting_approval",
    "awaiting_person",
    "posted",
    "unknown",
    "failed",
)
EXTERNAL_FINAL = ("posted", "failed")
MAX_EXTERNAL_ATTEMPTS = 5


class CommunityExternalReply(IdMixin, TimestampMixin, Base):
    """The brand's reply to a thread in a community beyond its own accounts (backlog 6.8.4),
    from an approved draft. By API it goes out only as ``community.external_reply`` through
    the Action Gateway; elsewhere a person posts it and the link they paste is recorded. One
    per thread that has not failed (a partial unique index), so a thread is answered once."""

    __tablename__ = "community_external_reply"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "idempotency_key"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "draft_id"],
            ["community_draft.organization_id", "community_draft.brand_id", "community_draft.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "thread_id"],
            [
                "community_thread.organization_id",
                "community_thread.brand_id",
                "community_thread.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "source_id"],
            [
                "community_source.organization_id",
                "community_source.brand_id",
                "community_source.id",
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
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("mode", EXTERNAL_MODES), name="mode_valid"),
        CheckConstraint("requester_type IN ('user', 'agent')", name="requester_valid"),
        CheckConstraint(
            "requester_type <> 'user' OR requested_by IS NOT NULL", name="person_named"
        ),
        CheckConstraint(_in("status", EXTERNAL_STATUSES), name="status_valid"),
        CheckConstraint(_in("written_by", WRITERS), name="writer_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "(mode = 'api') = (integration_account_id IS NOT NULL)", name="api_has_account"
        ),
        CheckConstraint(
            "mode = 'api' OR status IN ('awaiting_person', 'posted', 'failed')",
            name="person_statuses",
        ),
        CheckConstraint(
            "status <> 'posted' OR (url IS NOT NULL AND posted_at IS NOT NULL)",
            name="posted_has_link",
        ),
        CheckConstraint(
            "mode <> 'api' OR status <> 'posted' OR (external_id IS NOT NULL "
            "AND verified_at IS NOT NULL)",
            name="api_posted_is_verified",
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL", name="says_why"
        ),
        CheckConstraint(f"attempts BETWEEN 0 AND {MAX_EXTERNAL_ATTEMPTS}", name="attempts_range"),
        Index(
            "uq_community_external_reply_thread",
            "thread_id",
            unique=True,
            postgresql_where=sql_text("status <> 'failed'"),
        ),
        Index("ix_community_external_reply_source_day", "source_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    draft_id: Mapped[UUID]
    thread_id: Mapped[UUID]
    source_id: Mapped[UUID]
    mode: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(String(MAX_DRAFT))
    written_by: Mapped[str] = mapped_column(String(10))
    # Who asked for it: the person who approved the draft, or the agent at L4.
    requester_type: Mapped[str] = mapped_column(String(10))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    approved_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    # Whether the community rule held when it was asked (routine at L4).
    routine: Mapped[bool]
    status: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    attempts: Mapped[int] = mapped_column(Integer)
    integration_account_id: Mapped[UUID | None]
    action_request_id: Mapped[UUID | None]
    external_id: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(String(1000))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    posted_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
