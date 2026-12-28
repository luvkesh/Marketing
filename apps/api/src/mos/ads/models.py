"""Paid campaigns and the decisions about them (backlog 7.4; DATABASE_SCHEMA.md §2.6).

- ``ad_campaign``: a campaign on one of the brand's ad accounts, drafted from approved
  creative with its objective, hypothesis, the KPI that judges it, its budget, schedule and
  audience. Its policy checks are stored with it and run again before it launches. Drafts
  are cancelled, never deleted. A launch goes through the Action Gateway and the connector
  worker (``mos.ads.launch``, 7.4.2); pausing and resuming it are decisions
  (``mos.ads.decisions``, 7.4.3).
- ``ad_decision``: every change to a campaign, its launch first, is a decision with a
  rationale, the data it rests on (``data_refs``) and the outcome it expects; the outcome
  observed after its window is filled in later (7.4.3, P7 exit criterion 3). Decisions are
  never deleted.
- ``ad_group`` and ``advertisement`` (backlog 7.4.2 part 2): a launched campaign's ad
  groups (Meta: ad sets; Google: ad groups) with the audience the platform reads back for
  each, and their ads with the approved creative they show and the platform's ids of its
  uploaded images. Rows are written from what the platform reads back, never from what was
  asked alone; an ad that a creative swap replaced stays, paused, naming its successor.
- ``spend_check`` (backlog 7.5.1): per ad account and day, what the platform reported its
  campaigns spent against what the product's reservations allowed them that day, with the
  campaigns behind it. A day spending more than allowed by more than the organization's
  threshold (``spend_alert_threshold``, per currency) raises one alert, which a person
  acknowledges. Rows are kept; a later read of the day updates the numbers, never the
  alert.
- ``budget_stop`` (backlog 7.5.2): a hard budget the platforms' reported spend reached in
  one of its windows, once per window and version of the budget. It pauses the campaigns
  under it (``mos.ads.budget_stops``) and, while the budget stays as it was, keeps them
  from being resumed in that window. Rows are kept.
- ``ad_review`` (backlog 7.4.4): a person's request for the paid media agent to look at the
  brand's running campaigns, the input it was given and what came of it. Each proposal it
  makes is an ``ad_decision`` ``proposed`` by the agent (``review_id``), which a person
  approves (it is then asked of the Action Gateway as that person) or rejects; the agent
  never asks for anything itself. Rows are kept.
- ``ad_lead`` (Form Funnel and Chat-Click Ads): a person who sent a form ad's form or
  started a WhatsApp chat from a chat ad, as the brand's contact (``mos.ads.leads``).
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
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# draft → launching → active ⇄ paused → ended; failed when the gateway, an approver or the
# platform refused it; cancelled when a draft is dropped.
CAMPAIGN_STATUSES = ("draft", "launching", "active", "paused", "ended", "failed", "cancelled")
# While launching: asked of the gateway and queued, awaiting an approval, or its outcome
# unknown (the platform's answer was lost; it is found before anything is sent again).
LAUNCH_STATES = ("queued", "awaiting_approval", "unknown")
MAX_LAUNCH_ATTEMPTS = 5
BUDGET_KINDS = ("daily", "lifetime")
DECISION_KINDS = (
    "launch",
    "budget_change",
    "pause",
    "resume",
    "creative_swap",
    "audience_change",
)
# proposed → requested (asked of the Action Gateway) → executed → evaluated (the observed
# outcome is in); rejected by a person or the gateway; failed at the platform; withdrawn
# when its campaign was cancelled before it ran.
DECISION_STATUSES = (
    "proposed",
    "requested",
    "executed",
    "evaluated",
    "rejected",
    "failed",
    "withdrawn",
)
MAX_BUDGET_MINOR = 10**15
MAX_DATA_REFS = 20
SPEND_KINDS = ("estimated", "confirmed")
# As the platform reads them back.
PART_STATUSES = ("active", "paused", "removed")
MAX_THRESHOLD_PERCENT = 1000


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class AdCampaign(IdMixin, TimestampMixin, Base):
    __tablename__ = "ad_campaign"
    __table_args__ = (
        brand_fk(),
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
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
        ),
        UniqueConstraint("campaign_key"),
        UniqueConstraint("integration_account_id", "platform_ref"),
        CheckConstraint(_in("status", CAMPAIGN_STATUSES), name="status_valid"),
        CheckConstraint(_in("budget_kind", BUDGET_KINDS), name="budget_kind_valid"),
        CheckConstraint(
            f"budget_minor > 0 AND budget_minor <= {MAX_BUDGET_MINOR}", name="budget_range"
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint("last_day >= first_day", name="days_ordered"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("jsonb_typeof(audience) = 'object'", name="audience_object"),
        CheckConstraint("jsonb_typeof(checks) = 'array'", name="checks_list"),
        CheckConstraint(
            "destination_kind IN ('website', 'whatsapp', 'lead_form')",
            name="destination_kind_valid",
        ),
        CheckConstraint(
            "destination_detail IS NULL OR jsonb_typeof(destination_detail) = 'object'",
            name="destination_detail_object",
        ),
        CheckConstraint("char_length(btrim(hypothesis)) >= 10", name="hypothesis_stated"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="cancelled_complete"
        ),
        CheckConstraint(
            f"launch_state IS NULL OR {_in('launch_state', LAUNCH_STATES)}",
            name="launch_state_valid",
        ),
        CheckConstraint(
            "(status = 'launching') = (launch_state IS NOT NULL)", name="launching_state"
        ),
        CheckConstraint(
            "status NOT IN ('active', 'paused', 'ended') OR (platform_ref IS NOT NULL"
            " AND launched_at IS NOT NULL AND learning_until IS NOT NULL)",
            name="launched_complete",
        ),
        CheckConstraint(
            "launch_attempts >= 0 AND launch_requests >= launch_attempts", name="attempts_range"
        ),
        Index("ix_ad_campaign_brand", "organization_id", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    # The ad account it runs on (a connector with the Ads profile) and its channel.
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    # The approved creative it was drafted from (a hero post joins it with 7.3).
    adaptation_id: Mapped[UUID]
    # The planning campaign it belongs to, if any: its budgets bind it.
    campaign_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(200))
    # The platform's own objective (Meta's OUTCOME_*) or campaign type (Google's).
    objective: Mapped[str] = mapped_column(String(60))
    hypothesis: Mapped[str] = mapped_column(String(1000))
    # The registry KPI that says whether it worked.
    kpi_key: Mapped[str] = mapped_column(String(80))
    # Locations (ISO 3166-1 alpha-2), ages and languages, as the product keeps them.
    audience: Mapped[dict[str, Any]] = mapped_column(JSONB)
    budget_kind: Mapped[str] = mapped_column(String(10))
    budget_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    # Days of the ad account's time zone, as the platform reported it.
    first_day: Mapped[date] = mapped_column(Date)
    last_day: Mapped[date] = mapped_column(Date)
    time_zone: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="draft")
    # What the platform's campaign is found by (``mos.connectors.ads.tag``), and its id.
    campaign_key: Mapped[str] = mapped_column(String(120))
    platform_ref: Mapped[str | None] = mapped_column(String(300))
    # The newest policy checks: [{"code", "passed", "message"}].
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Its launch (7.4.2): the state while launching, the attempts made through the
    # connector worker and the gateway requests asked, who asked and when (each request
    # after the first is asked as that person), why it stopped, when the platform's
    # campaign read back active, and the end of the platform's learning period (only a
    # pause until then).
    launch_state: Mapped[str | None] = mapped_column(String(20))
    launch_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Gateway requests asked for its launch (each its own idempotency key).
    launch_requests: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    launch_requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    launch_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    launched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    learning_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Where its ads link to (an https address); a website ad needs one (7.4.2 part 2).
    destination_url: Mapped[str | None] = mapped_column(String(2000))
    # Where its ads send people (``mos.connectors.ads.DESTINATIONS``): a website, a chat
    # with the brand's WhatsApp number, or a form inside the ad; and a chat ad's greeting
    # and ready questions or a form ad's form and button (``destination_detail``).
    destination_kind: Mapped[str] = mapped_column(
        String(12), default="website", server_default="website"
    )
    destination_detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class AdGroup(IdMixin, TimestampMixin, Base):
    __tablename__ = "ad_group"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
        ),
        UniqueConstraint("group_key"),
        UniqueConstraint("ad_campaign_id", "platform_ref"),
        CheckConstraint(_in("status", PART_STATUSES), name="status_valid"),
        CheckConstraint("jsonb_typeof(audience) = 'object'", name="audience_object"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_ad_group_campaign", "organization_id", "ad_campaign_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    ad_campaign_id: Mapped[UUID]
    # What the platform's ad group is found by (``mos.connectors.ads.tag``), and its id.
    group_key: Mapped[str] = mapped_column(String(160))
    platform_ref: Mapped[str] = mapped_column(String(300))
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10))
    # Who it reaches, as the platform reads it back (``mos.connectors.ads.Audience``).
    audience: Mapped[dict[str, Any]] = mapped_column(JSONB)
    data_realm: Mapped[str] = mapped_column(String(10))
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)


class Advertisement(IdMixin, TimestampMixin, Base):
    __tablename__ = "advertisement"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_group_id"],
            ["ad_group.organization_id", "ad_group.brand_id", "ad_group.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        UniqueConstraint("ad_key"),
        UniqueConstraint("ad_group_id", "platform_ref"),
        CheckConstraint(_in("status", PART_STATUSES), name="status_valid"),
        CheckConstraint(
            "jsonb_typeof(media) = 'array' AND jsonb_array_length(media) >= 1",
            name="media_given",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("replaced_by_id IS NULL OR replaced_by_id <> id", name="not_itself"),
        Index("ix_advertisement_group", "organization_id", "ad_group_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    ad_campaign_id: Mapped[UUID]
    ad_group_id: Mapped[UUID]
    # The approved creative it shows.
    adaptation_id: Mapped[UUID]
    ad_key: Mapped[str] = mapped_column(String(160))
    platform_ref: Mapped[str] = mapped_column(String(300))
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10))
    # The platform's creative (Meta: an ad creative id) and the images it shows:
    # [{"asset_version_id", "sha256", "platform_ref"}] (Meta: image hash; Google: asset).
    creative_ref: Mapped[str | None] = mapped_column(String(300))
    media: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # The platform's own word on it (Meta's effective_status: PENDING_REVIEW, say).
    platform_status: Mapped[str | None] = mapped_column(String(40))
    # The platform's id of the form inside the ad (a form ad), as read back.
    lead_form_ref: Mapped[str | None] = mapped_column(String(300))
    # The decision that made it (its launch or a creative swap) and the ad that replaced it.
    decision_id: Mapped[UUID | None]
    replaced_by_id: Mapped[UUID | None]
    data_realm: Mapped[str] = mapped_column(String(10))
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AdDecision(IdMixin, TimestampMixin, Base):
    __tablename__ = "ad_decision"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("kind", DECISION_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", DECISION_STATUSES), name="status_valid"),
        CheckConstraint(_in("proposed_by_type", ("user", "agent")), name="proposer_valid"),
        CheckConstraint("char_length(btrim(rationale)) >= 10", name="rationale_stated"),
        CheckConstraint(
            "jsonb_typeof(data_refs) = 'array'"
            f" AND jsonb_array_length(data_refs) BETWEEN 1 AND {MAX_DATA_REFS}",
            name="data_refs_given",
        ),
        CheckConstraint(
            "jsonb_typeof(expected_outcome) = 'object'"
            " AND expected_outcome ? 'kpi_key' AND expected_outcome ? 'within_days'",
            name="expected_outcome_given",
        ),
        CheckConstraint("jsonb_typeof(change) = 'object'", name="change_object"),
        CheckConstraint(
            "status <> 'evaluated' OR observed_outcome IS NOT NULL", name="evaluated_observed"
        ),
        Index("ix_ad_decision_campaign", "ad_campaign_id", "created_at"),
        # One change in flight per campaign at a time.
        Index(
            "uq_ad_decision_in_flight",
            "ad_campaign_id",
            unique=True,
            postgresql_where=text("status = 'requested' AND kind <> 'launch'"),
        ),
        CheckConstraint(
            "attempts >= 0 AND requests >= 0 AND attempts <= requests * 5",
            name="attempts_range",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "review_id"],
            ["ad_review.organization_id", "ad_review.brand_id", "ad_review.id"],
        ),
        CheckConstraint("review_id IS NULL OR proposed_by_type = 'agent'", name="review_by_agent"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    ad_campaign_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(20))
    # What it changes (a budget change's new budget); empty for a launch or a pause.
    change: Mapped[dict[str, Any]] = mapped_column(JSONB)
    rationale: Mapped[str] = mapped_column(String(2000))
    # What it rests on: kpi:<key>, calculation:<id>, observation:<id>, spend:<id>,
    # ad_campaign:<id>, each checked to exist in the organization.
    data_refs: Mapped[list[str]] = mapped_column(JSONB)
    # {"kpi_key", "direction": increase|decrease|at_most|at_least, "change_percent" or
    # "target", "within_days"}.
    expected_outcome: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Filled in once the window after it ran is over (7.4.3), with its classification.
    observed_outcome: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(12), default="proposed")
    action_request_id: Mapped[UUID | None]
    proposed_by_type: Mapped[str] = mapped_column(String(10))
    proposed_by_ref: Mapped[str] = mapped_column(String(200))
    # The first day its outcome may be judged: the day it ran plus ``within_days``.
    evaluate_after: Mapped[date | None] = mapped_column(Date)
    # A change's way through the gateway and the connector worker (7.4.3): who asked for it
    # and when, the gateway requests asked and attempts made, why it stopped, when it ran.
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requests: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    reason: Mapped[str | None] = mapped_column(String(1000))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Proposed by the paid media agent (7.4.4): the review it answered, and its notes for the
    # person who decides ({"confidence", "warnings", "campaign_version"}, then "decided_by",
    # "decided_at" and "note" once a person decided).
    review_id: Mapped[UUID | None]
    agent_notes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class SpendCheck(IdMixin, TimestampMixin, Base):
    __tablename__ = "spend_check"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        UniqueConstraint("integration_account_id", "day"),
        CheckConstraint(_in("kind", SPEND_KINDS), name="kind_valid"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            "reported_minor >= 0 AND allowed_minor >= 0 AND over_minor >= 0"
            " AND over_minor <= reported_minor",
            name="amounts_range",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("jsonb_typeof(campaigns) = 'array'", name="campaigns_list"),
        CheckConstraint("jsonb_typeof(threshold) = 'object'", name="threshold_object"),
        CheckConstraint("alerted_at IS NULL OR over_minor > 0", name="alert_over"),
        CheckConstraint(
            "(acknowledged_at IS NULL) = (acknowledged_by IS NULL)"
            " AND (acknowledged_at IS NULL OR alerted_at IS NOT NULL)",
            name="acknowledged_complete",
        ),
        Index("ix_spend_check_brand_day", "organization_id", "brand_id", "day"),
        Index(
            "ix_spend_check_open_alerts",
            "organization_id",
            "brand_id",
            postgresql_where=text("alerted_at IS NOT NULL AND acknowledged_at IS NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    # A day of the ad account's time zone.
    day: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    # What the platform reported for the day, over every campaign of the account.
    reported_minor: Mapped[int] = mapped_column(BigInteger)
    # The most the product's reservations allowed the account's campaigns that day.
    allowed_minor: Mapped[int] = mapped_column(BigInteger)
    # What campaigns spent past what they were allowed, summed (a campaign the product
    # never reserved for is allowed nothing).
    over_minor: Mapped[int] = mapped_column(BigInteger)
    # Confirmed once every campaign's day is; estimated while the platform may revise it.
    kind: Mapped[str] = mapped_column(String(10))
    # [{"campaign_ref", "reported_minor", "allowed_minor", "over_minor", "reserved",
    #   "kind"}], one per campaign the platform reported for the day.
    campaigns: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # What the day was last compared with: {"amount_minor", "percent"}.
    threshold: Mapped[dict[str, Any]] = mapped_column(JSONB)
    data_realm: Mapped[str] = mapped_column(String(10))
    sync_run_id: Mapped[UUID | None]
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Once per account and day: when the day first went past the threshold.
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    acknowledgement: Mapped[str | None] = mapped_column(String(500))


class SpendAlertThreshold(IdMixin, TimestampMixin, Base):
    """How far past what it was allowed an ad account's day may spend before it alerts, per
    organization and currency: both the amount and the percent must be passed (backlog
    7.5.1). An organization without one for a currency uses ``spend_checks.DEFAULT``."""

    __tablename__ = "spend_alert_threshold"
    __table_args__ = (
        UniqueConstraint("organization_id", "currency"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            f"amount_minor >= 0 AND amount_minor <= {MAX_BUDGET_MINOR}", name="amount_range"
        ),
        CheckConstraint(
            f"percent >= 0 AND percent <= {MAX_THRESHOLD_PERCENT}", name="percent_range"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    currency: Mapped[str] = mapped_column(String(3))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    percent: Mapped[int] = mapped_column(SmallInteger)
    updated_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))


class BudgetStop(IdMixin, TimestampMixin, Base):
    """A hard budget reached by the spend the ad platforms reported, in one of its windows
    (backlog 7.5.2): the campaigns under it are paused, asked by the budget itself."""

    __tablename__ = "budget_stop"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "budget_id"], ["budget.organization_id", "budget.id"]
        ),
        UniqueConstraint("budget_id", "window_start", "budget_version"),
        CheckConstraint(_in("kind", SPEND_KINDS), name="kind_valid"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint("window_end > window_start", name="window_valid"),
        CheckConstraint("spent_minor > 0 AND spent_minor >= limit_minor", name="reached"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("paused >= 0 AND failed >= 0", name="counts_positive"),
        Index("ix_budget_stop_budget", "organization_id", "budget_id", "window_start"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    budget_id: Mapped[UUID]
    # The budget as it was when it was reached: a change to it (a higher limit, say) is a
    # new version, which its spend has to reach again.
    budget_version: Mapped[int] = mapped_column(Integer)
    # The window, in the budget's time zone (end excluded).
    window_start: Mapped[date] = mapped_column(Date)
    window_end: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    limit_minor: Mapped[int] = mapped_column(BigInteger)
    # What the platforms reported in the window when it was reached: estimated while any
    # of it may still be revised.
    spent_minor: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(10))
    # The realm of the ad account whose read reached it.
    data_realm: Mapped[str] = mapped_column(String(10))
    integration_account_id: Mapped[UUID]
    sync_run_id: Mapped[UUID | None]
    reached_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Campaigns it paused and those it could not (they stay active, with the reason), and
    # when no campaign under it was left to ask.
    paused: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


REVIEW_STATUSES = ("requested", "analysing", "answered", "failed")
OPEN_REVIEW = ("requested", "analysing")
MAX_REVIEW_CAMPAIGNS = 10


class AdReview(IdMixin, TimestampMixin, Base):
    """A person's request for the paid media agent (backlog 7.4.4). What the agent is given
    is kept as asked (``request``: the running campaigns as they were); its proposals become
    ``ad_decision`` rows ``proposed`` by the agent, and those its checks refused are kept in
    ``dropped`` with why, for the person to read."""

    __tablename__ = "ad_review"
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
        CheckConstraint(_in("status", REVIEW_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL", name="answered_has_run"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_has_reason"),
        CheckConstraint(f"campaigns BETWEEN 1 AND {MAX_REVIEW_CAMPAIGNS}", name="campaigns_range"),
        Index("ix_ad_review_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # The agent's input (agents.contracts.MediaReviewRequest) as it was when asked.
    request: Mapped[dict[str, Any]] = mapped_column(JSONB)
    campaigns: Mapped[int] = mapped_column(Integer)
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    gaps: Mapped[list[str]] = mapped_column(JSONB, default=list)
    confidence: Mapped[str | None] = mapped_column(String(6))
    # Proposals its checks refused: {"campaign_ref", "kind", "rationale", "issues"}.
    dropped: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    reason: Mapped[str | None] = mapped_column(String(1000))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))


LEAD_KINDS = ("form", "chat")


class AdLead(IdMixin, TimestampMixin, Base):
    """A person an ad brought (Form Funnel and Chat-Click Ads): one who sent the form in a
    form ad (``form``: Meta's lead, by its id) or started a WhatsApp chat by tapping a chat
    ad (``chat``: the first message, which carries the ad's id). The person is the brand's
    contact (``contact_id``; a chat from someone Meta names only by its user id has none);
    their contact details live on the contact, so ``answers`` keeps only the rest (the
    form's own questions and the city). ``ad_campaign_id`` is the campaign the ad is in when
    the product made it, else None (an ad made in Ads Manager). ``consented``: the form's
    consent box was ticked (None: it had none, or a chat). Rows are kept; one per platform
    id per account (``integration_account_id``: the ad account for a form, the WhatsApp
    account for a chat), so a lead read twice is kept once."""

    __tablename__ = "ad_lead"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
        ),
        UniqueConstraint("integration_account_id", "platform_lead_id"),
        CheckConstraint(_in("kind", LEAD_KINDS), name="kind_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("jsonb_typeof(answers) = 'object'", name="answers_object"),
        CheckConstraint("kind = 'form' OR consented IS NULL", name="consent_from_form"),
        Index("ix_ad_lead_campaign", "organization_id", "ad_campaign_id", "received_at"),
        Index("ix_ad_lead_brand", "organization_id", "brand_id", "received_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(8))
    platform_lead_id: Mapped[str] = mapped_column(String(200))
    ad_campaign_id: Mapped[UUID | None]
    ad_ref: Mapped[str | None] = mapped_column(String(300))
    form_ref: Mapped[str | None] = mapped_column(String(300))
    contact_id: Mapped[UUID | None]
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB)
    consented: Mapped[bool | None]
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
