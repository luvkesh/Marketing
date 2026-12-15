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
