"""Marketing strategy versions and the campaign tree (backlog 3.4.1), the content calendar
with its revision history (3.5.1), AI agents' proposed calendar changes (3.5.3), and the
monthly plans the CMO planner drafts (3.4.3).

A strategy covers one brand and one period (a quarter, a year). It is written as a draft,
sent for review, and approved by a person who may approve strategies and did not write it.
An approved version never changes (a database trigger, migration 0041); a later version for
the same period supersedes it when that one is approved. Versions are never deleted.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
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
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# draft: being written. in_review: sent for approval. approved: the brand's strategy for the
# period. superseded: a later approved version replaced it.
STRATEGY_STATUSES = ("draft", "in_review", "approved", "superseded")
OPEN_STRATEGY = ("draft", "in_review")
REALMS = ("live", "demo", "test")
CREATORS = ("user", "agent")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class MarketingStrategy(IdMixin, TimestampMixin, Base):
    __tablename__ = "marketing_strategy"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "period_start", "period_end", "version"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "based_on_id"],
            [
                "marketing_strategy.organization_id",
                "marketing_strategy.brand_id",
                "marketing_strategy.id",
            ],
        ),
        CheckConstraint(_in("status", STRATEGY_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint("period_end >= period_start", name="period_order"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "(status IN ('approved', 'superseded')) = (approved_at IS NOT NULL)",
            name="approved_has_time",
        ),
        CheckConstraint(
            "(status = 'superseded') = (superseded_at IS NOT NULL)", name="superseded_has_time"
        ),
        # One version being written or reviewed, and one approved, per brand and period.
        Index(
            "uq_marketing_strategy_open",
            "brand_id",
            "period_start",
            "period_end",
            unique=True,
            postgresql_where="status IN ('draft', 'in_review')",
        ),
        Index(
            "uq_marketing_strategy_approved",
            "brand_id",
            "period_start",
            "period_end",
            unique=True,
            postgresql_where="status = 'approved'",
        ),
        Index("ix_marketing_strategy_brand", "brand_id", "period_start", "version"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text)
    # [{key, name, description, mix_target_pct}] (service.check_pillars).
    pillars: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # The brand's objectives this strategy pursues (checked by the service; no FK on arrays).
    objective_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid))
    status: Mapped[str] = mapped_column(String(12), default="draft")
    data_realm: Mapped[str] = mapped_column(String(10))
    # The version this one was copied from, if any (for the history and diff).
    based_on_id: Mapped[UUID | None]
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by_id: Mapped[UUID | None]
    # Set when sent back to draft by someone else, or when approved.
    review_note: Mapped[str | None] = mapped_column(String(1000))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by_id: Mapped[UUID | None]
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_by_id: Mapped[UUID | None]


# planned: not started. active: running. on_hold: stopped for now (a planning status; the
# governance pause switches are separate). completed / cancelled: finished, never reopened.
CAMPAIGN_STATUSES = ("planned", "active", "on_hold", "completed", "cancelled")
CAMPAIGN_TYPES = (
    "always_on",
    "launch",
    "seasonal",
    "promotion",
    "brand_building",
    "performance",
    "other",
)


class Campaign(IdMixin, TimestampMixin, Base):
    """A node of the brand's campaign tree (PRD PLN-01): a programme, its campaigns and their
    flights, at most ``planning.campaigns.MAX_DEPTH`` levels deep."""

    __tablename__ = "campaign"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "parent_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "strategy_id"],
            [
                "marketing_strategy.organization_id",
                "marketing_strategy.brand_id",
                "marketing_strategy.id",
            ],
        ),
        CheckConstraint(_in("status", CAMPAIGN_STATUSES), name="status_valid"),
        CheckConstraint(_in("campaign_type", CAMPAIGN_TYPES), name="type_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="date_order"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="not_own_parent"),
        CheckConstraint(
            "status NOT IN ('on_hold', 'cancelled') OR status_reason IS NOT NULL",
            name="hold_or_cancel_why",
        ),
        Index("ix_campaign_brand", "brand_id", "status", "start_date"),
        Index("ix_campaign_parent", "parent_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "repeated_from_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
            name="fk_campaign_repeated_from",
        ),
        Index("ix_campaign_repeated_from", "repeated_from_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    parent_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(200))
    campaign_type: Mapped[str] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date] = mapped_column(Date)
    # NULL: open-ended (always-on).
    end_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="planned")
    status_reason: Mapped[str | None] = mapped_column(String(500))
    # Checked by the service: objectives of the brand, KPI keys in the registry.
    objective_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid))
    kpi_keys: Mapped[list[str]] = mapped_column(ARRAY(String(60)))
    # The approved strategy version it carries out, if any.
    strategy_id: Mapped[UUID | None]
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    # The campaign this one was made again from (``planning.repeat``), if any.
    repeated_from_id: Mapped[UUID | None]


# The content calendar (backlog 3.5.1; PRD PLN-02, PLN-03).
# idea: proposed, not committed. planned: committed to the date. in_production: being made.
# ready: made and approved, waiting for its slot. cancelled: dropped (with a reason).
# Publishing (P4) adds its own states.
ENTRY_STATUSES = ("idea", "planned", "in_production", "ready", "cancelled")
REVISION_CHANGES = ("created", "edited", "status")
ACTORS = ("user", "agent")


class CalendarEntry(IdMixin, TimestampMixin, Base):
    """One planned piece of content: what, for whom, where, when, and why (the objective it
    serves and the KPI that judges it). Every change makes a revision."""

    __tablename__ = "calendar_entry"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "plan_id"],
            ["monthly_plan.organization_id", "monthly_plan.brand_id", "monthly_plan.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "strategy_id"],
            [
                "marketing_strategy.organization_id",
                "marketing_strategy.brand_id",
                "marketing_strategy.id",
            ],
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
            ["organization_id", "brand_id", "opportunity_id"],
            [
                "content_opportunity.organization_id",
                "content_opportunity.brand_id",
                "content_opportunity.id",
            ],
        ),
        CheckConstraint(_in("status", ENTRY_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint(
            "(pillar_key IS NULL) = (strategy_id IS NULL)", name="pillar_from_strategy"
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_calendar_entry_brand_planned", "brand_id", "planned_at"),
        Index("ix_calendar_entry_campaign", "campaign_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "series_id"],
            ["post_series.organization_id", "post_series.brand_id", "post_series.id"],
            name="fk_calendar_entry_series",
        ),
        CheckConstraint(
            "(series_id IS NULL) = (series_number IS NULL)", name="series_names_its_number"
        ),
        Index("ix_calendar_entry_series", "series_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    topic: Mapped[str] = mapped_column(String(300))
    brief: Mapped[str | None] = mapped_column(Text)
    # Every entry serves an objective and is judged by a KPI from the registry (P3 exit 3).
    objective_id: Mapped[UUID]
    kpi_key: Mapped[str] = mapped_column(String(60))
    campaign_id: Mapped[UUID | None]
    # A content pillar of the approved strategy covering the planned day, and that version.
    strategy_id: Mapped[UUID | None]
    pillar_key: Mapped[str | None] = mapped_column(String(40))
    audience_segment_id: Mapped[UUID | None]
    opportunity_id: Mapped[UUID | None]
    channel: Mapped[str] = mapped_column(String(30))
    format: Mapped[str] = mapped_column(String(30))
    # The instant in UTC, and the IANA time zone it was planned in (the brand's).
    planned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(15), default="planned")
    # Bumped by every revision; the latest revision has this version.
    version: Mapped[int] = mapped_column(Integer, default=1)
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    # The monthly plan the entry came from, if any (backlog 3.4.3).
    plan_id: Mapped[UUID | None]
    # The post series it is part of (``planning.series``), and its place in it (1 = first).
    series_id: Mapped[UUID | None]
    series_number: Mapped[int | None] = mapped_column(Integer)


# A post series (``planning.series``): how its posts are spread over the days, and the story
# they tell together.
SERIES_STORIES = ("theme", "build_up", "explainer", "before_events")
SERIES_SCHEDULES = ("daily", "weekly", "every_n_days", "dates", "events")


class PostSeries(IdMixin, Base):
    """One part of a campaign: a run of posts on days worked out from a schedule, each with its
    place in a story (a weekly theme, a teaser-clues-reveal build-up, explainers, a post before
    each event). Append-only: the posts are ordinary calendar entries and change there."""

    __tablename__ = "post_series"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("campaign_id", "part"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "objective_id"],
            ["business_objective.organization_id", "business_objective.id"],
        ),
        CheckConstraint(_in("story", SERIES_STORIES), name="story_valid"),
        CheckConstraint(_in("schedule_kind", SERIES_SCHEDULES), name="schedule_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("part >= 1", name="part_positive"),
        CheckConstraint("post_count >= 1", name="has_posts"),
        CheckConstraint("jsonb_typeof(schedule) = 'object'", name="schedule_is_object"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    campaign_id: Mapped[UUID]
    # 1 for the campaign's first series; a follow-up series is 2, and so on.
    part: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    story: Mapped[str] = mapped_column(String(20))
    theme: Mapped[str] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)
    schedule_kind: Mapped[str] = mapped_column(String(20))
    # The schedule as asked for (days of the week, dates, events, time of day, lead time).
    schedule: Mapped[dict[str, Any]] = mapped_column(JSONB)
    channel: Mapped[str] = mapped_column(String(30))
    format: Mapped[str] = mapped_column(String(30))
    objective_id: Mapped[UUID]
    kpi_key: Mapped[str] = mapped_column(String(60))
    post_count: Mapped[int] = mapped_column(Integer)
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CalendarEntryRevision(IdMixin, Base):
    """Append-only history of a calendar entry: who changed it (a person, or an agent
    execution), why, and the entry before and after (PRD PLN-03; P3 exit 4)."""

    __tablename__ = "calendar_entry_revision"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "proposal_id"],
            ["calendar_change_proposal.organization_id", "calendar_change_proposal.id"],
        ),
        UniqueConstraint("entry_id", "version"),
        CheckConstraint(_in("change", REVISION_CHANGES), name="change_valid"),
        CheckConstraint(_in("actor_type", ACTORS), name="actor_valid"),
        CheckConstraint(
            "(actor_type = 'user' AND user_id IS NOT NULL AND agent_execution_id IS NULL) OR "
            "(actor_type = 'agent' AND agent_execution_id IS NOT NULL AND user_id IS NULL)",
            name="names_its_actor",
        ),
        CheckConstraint("(change = 'created') = (before IS NULL)", name="before_unless_created"),
        CheckConstraint("change <> 'edited' OR reason IS NOT NULL", name="edit_has_reason"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    entry_id: Mapped[UUID]
    # The entry's version after this change.
    version: Mapped[int] = mapped_column(Integer)
    change: Mapped[str] = mapped_column(String(10))
    changed_fields: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    # SQL NULL, not JSON null, so the check can see a creation.
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    after: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(String(1000))
    actor_type: Mapped[str] = mapped_column(String(10))
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    agent_execution_id: Mapped[UUID | None]
    # The agent's proposal this change carries out: applied by the agent itself when the
    # gateway allowed it, or accepted by the person named above.
    proposal_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


PROPOSAL_KINDS = ("edit", "status")
# pending: waits for a person. applied: the gateway allowed it and the agent's change was made.
# accepted / rejected: a person decided. refused: the gateway denied it (a pause, no
# delegation, a policy rule), so nobody can accept it.
PROPOSAL_STATUSES = ("pending", "applied", "accepted", "rejected", "refused")


class CalendarChangeProposal(IdMixin, Base):
    """An AI agent's change to a calendar entry (backlog 3.5.3), decided by the Action Gateway
    as ``calendar.revise_future``. Applied at once when allowed (the entry more than 48 hours
    ahead, at a level that lets the agent act alone); otherwise it waits here for a person."""

    __tablename__ = "calendar_change_proposal"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("action_request_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("kind", PROPOSAL_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", PROPOSAL_STATUSES), name="status_valid"),
        CheckConstraint(
            "(kind = 'edit' AND changes IS NOT NULL AND target_status IS NULL) OR "
            "(kind = 'status' AND target_status IS NOT NULL AND changes IS NULL)",
            name="kind_has_its_change",
        ),
        CheckConstraint(
            "(status IN ('accepted', 'rejected')) = (decided_by IS NOT NULL)",
            name="decided_by_a_person",
        ),
        CheckConstraint("(decided_by IS NULL) = (decided_at IS NULL)", name="decided_at_set"),
        CheckConstraint("base_version >= 1", name="base_version_positive"),
        Index("ix_calendar_change_proposal_brand_status", "brand_id", "status"),
        Index("ix_calendar_change_proposal_entry", "entry_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    entry_id: Mapped[UUID]
    # The entry version the agent saw. A person can accept only while the entry is unchanged.
    base_version: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(10))
    # Edits: the fields and their new values, as JSON (ids and times as strings).
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    target_status: Mapped[str | None] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(1000))
    agent_execution_id: Mapped[UUID]
    # "<id>@<version>", the requester the gateway saw.
    agent_ref: Mapped[str] = mapped_column(String(80))
    action_request_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# requested: a person asked; the workflow has not started. drafting: the planner is working.
# escalated: items stayed invalid after one retry; a person sees why and may approve the
# valid ones. proposed: valid, waiting for a person (the gateway kept it for one, or the Brand
# Guardian asked for changes). applied: its entries are on the calendar. rejected: a person
# said no. refused: the gateway denied it. failed: the planner could not run (reason says why).
PLAN_STATUSES = (
    "requested",
    "drafting",
    "escalated",
    "proposed",
    "applied",
    "rejected",
    "refused",
    "failed",
)
OPEN_PLAN = ("requested", "drafting")
WAITING_PLAN = ("escalated", "proposed")


class MonthlyPlan(IdMixin, TimestampMixin, Base):
    """A month of calendar entries drafted by the CMO planner (backlog 3.4.3). Items are kept
    as the planner gave them, each with the issues the calendar's rules found; only items
    without issues become entries."""

    __tablename__ = "monthly_plan"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "planner_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "month_kit_id"],
            ["month_kit.organization_id", "month_kit.brand_id", "month_kit.id"],
        ),
        CheckConstraint(_in("status", PLAN_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("extract(day from month) = 1", name="month_starts_on_day_one"),
        CheckConstraint("entries_wanted BETWEEN 1 AND 60", name="entries_wanted_range"),
        CheckConstraint("attempts BETWEEN 0 AND 2", name="attempts_range"),
        CheckConstraint(
            "(status IN ('applied', 'rejected')) OR decided_by IS NULL", name="decided_when_closed"
        ),
        # One plan at work per brand and month.
        Index(
            "uq_monthly_plan_open",
            "brand_id",
            "month",
            unique=True,
            postgresql_where="status IN ('requested', 'drafting')",
        ),
        Index("ix_monthly_plan_brand_month", "brand_id", "month"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    month: Mapped[date] = mapped_column(Date)
    entries_wanted: Mapped[int] = mapped_column(Integer)
    constraints: Mapped[list[str]] = mapped_column(ARRAY(String(300)), default=list)
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    planner_execution_id: Mapped[UUID | None]
    summary: Mapped[str | None] = mapped_column(Text)
    # The planner's items, each with "issues": [{"code", "message"}] from the calendar rules.
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # The Brand Guardian's review of the plan: {"verdict", "issues"}.
    review: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    action_request_id: Mapped[UUID | None]
    # Why a plan failed or was escalated, for the person reading it.
    reason: Mapped[str | None] = mapped_column(String(1000))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10), default="live")
    # The one-click month plan this plan is part of (backlog 3.4.4): such a plan always waits
    # for a person, and is approved or rejected with its kit.
    month_kit_id: Mapped[UUID | None] = mapped_column(index=True)


KIT_STATUSES = ("requested", "working", "ready", "applied", "rejected", "failed")
# Being drafted, or drafted and waiting for the person: one such kit per brand and month.
OPEN_KIT = ("requested", "working")
LIVE_KIT = ("requested", "working", "ready")
KIT_STEPS = ("ideas", "strategy", "calendar")


class MonthKit(IdMixin, TimestampMixin, Base):
    """A month planned in one go (backlog 3.4.4): from one goal, the opportunity analyst
    suggests ideas, the CMO strategist drafts a strategy for the month, and the CMO monthly
    planner drafts the calendar. Each part is kept in its own table under its own rules; the
    kit names them, says how each step went, and is approved or rejected once by a person."""

    __tablename__ = "month_kit"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "objective_id"],
            ["business_objective.organization_id", "business_objective.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "suggestion_id"],
            [
                "opportunity_suggestion.organization_id",
                "opportunity_suggestion.brand_id",
                "opportunity_suggestion.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "strategy_id"],
            [
                "marketing_strategy.organization_id",
                "marketing_strategy.brand_id",
                "marketing_strategy.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("status", KIT_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("extract(day from month) = 1", name="month_starts_on_day_one"),
        CheckConstraint("entries_wanted BETWEEN 1 AND 60", name="entries_wanted_range"),
        CheckConstraint(
            "(status IN ('applied', 'rejected')) = (decided_by IS NOT NULL)",
            name="decided_when_closed",
        ),
        Index(
            "uq_month_kit_live",
            "brand_id",
            "month",
            unique=True,
            postgresql_where="status IN ('requested', 'working', 'ready')",
        ),
        Index("ix_month_kit_brand_month", "brand_id", "month"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    month: Mapped[date] = mapped_column(Date)
    # The goal the person chose to lead with.
    objective_id: Mapped[UUID]
    entries_wanted: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    # The idea request made with the kit (none when the brand had no research findings).
    suggestion_id: Mapped[UUID | None]
    # The strategy version the strategist drafted for the month (none when the step was
    # skipped: an approved strategy already covers the month, or the strategist cannot run).
    strategy_id: Mapped[UUID | None]
    # {"ideas" | "strategy" | "calendar": {"status": waiting | running | done | skipped |
    # failed, "note": why, for the person reading}}.
    steps: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # Why a kit failed, for the person reading it.
    reason: Mapped[str | None] = mapped_column(String(1000))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(1000))
    # What the approval did: {"ideas_accepted", "strategy_approved", "entries_created"}.
    outcome: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    data_realm: Mapped[str] = mapped_column(String(10), default="live")
