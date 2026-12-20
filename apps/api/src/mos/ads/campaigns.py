"""Draft paid campaigns and their decisions (backlog 7.4.1).

A campaign is drafted on one of the brand's ad accounts from approved creative, with the
platform's objective, a hypothesis, the registry KPI that judges it, a budget in the ad
account's currency, its days in the account's time zone (both as the platform reports
them) and an audience. Its launch is its first decision: a rationale, the data it rests on
and the outcome it expects, or the draft is refused (422). Data refs are checked to exist
in the organization; nothing here asks a model anything.

The draft's policy checks are deterministic and stored with it: the ad account is active,
the creative is approved and its newest QA passed, its ad can be made from it (text, a
destination and stored images, where the platform's ads are built: ``groups``), the first
day is not past. They run
again on demand and before launch (7.4.2), which also needs every check passing and the
Action Gateway's budget hold. Spend limits stay the budget ledger's: ``most_minor`` is
what the campaign could cost by the platform's own rules (``mos.connectors.ads.exposure``),
the amount launch will reserve.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal, Self, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import groups
from mos.ads.models import MAX_BUDGET_MINOR, MAX_DATA_REFS, AdCampaign, AdDecision
from mos.audit import service as audit
from mos.budget import spend as spend_ledger
from mos.budget.models import SpendRecord
from mos.connectors import ads as ad_rules
from mos.connectors.sdk import AdAccountRead, AdBudget, Ads, AdsConnector, BudgetKind
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative import adaptations
from mos.creative import qa as creative_qa
from mos.creative.models import ChannelAdaptation
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import MetricCalculation, MetricObservation
from mos.measurement.registry import registry
from mos.planning.models import Campaign
from mos.plans import features

MAX_DAYS = 366
MAX_NAME = ad_rules.MAX_NAME - 20
REF = re.compile(r"^(kpi|calculation|observation|spend|ad_campaign):([A-Za-z0-9_.:-]{1,120})$")
COUNTRY = re.compile(r"^[A-Z]{2}$")
LANGUAGE = re.compile(r"^[a-z]{2,3}$")
TARGET = r"^-?\d{1,12}(\.\d{1,6})?$"


class InterestIn(BaseModel):
    id: str = Field(pattern=r"^\d{1,20}$", description="The platform's own id (Meta's).")
    name: str = Field(default="", max_length=200)


class AudienceIn(BaseModel):
    """Who the campaign's ad group reaches, in the product's own words; each platform takes
    what its docs offer (Google: ages in its ranges, no languages or interests) and the
    rest is refused (422 ``audience_not_offered``), never dropped."""

    locations: list[str] = Field(min_length=1, max_length=50, description="ISO 3166-1 alpha-2.")
    age_min: int = Field(default=18, ge=13, le=65)
    age_max: int = Field(default=65, ge=13, le=65, description="65 means 65 and over.")
    genders: list[Literal["female", "male"]] = Field(
        default_factory=list, max_length=2, description="None: everyone."
    )
    languages: list[str] = Field(default_factory=list, max_length=20, description="ISO 639.")
    interests: list[InterestIn] = Field(
        default_factory=list, max_length=25, description="Meta only: ids from its Targeting Search."
    )

    @field_validator("genders")
    @classmethod
    def _genders(cls, v: list[Literal["female", "male"]]) -> list[Literal["female", "male"]]:
        out = sorted(set(v))
        return [] if len(out) == 2 else out  # both is everyone

    @field_validator("locations")
    @classmethod
    def _countries(cls, v: list[str]) -> list[str]:
        out = sorted({x.strip().upper() for x in v})
        if not all(COUNTRY.match(x) for x in out):
            raise ValueError("locations are two-letter country codes")
        return out

    @field_validator("languages")
    @classmethod
    def _languages(cls, v: list[str]) -> list[str]:
        out = sorted({x.strip().lower() for x in v})
        if not all(LANGUAGE.match(x) for x in out):
            raise ValueError("languages are two- or three-letter codes")
        return out

    @model_validator(mode="after")
    def _ages(self) -> Self:
        if self.age_min > self.age_max:
            raise ValueError("age_min is above age_max")
        return self


class OutcomeIn(BaseModel):
    """What the decision expects of the campaign's KPI, and by when."""

    kpi_key: str = Field(min_length=1, max_length=80)
    direction: Literal["increase", "decrease", "at_most", "at_least"]
    # increase and decrease: by how much, in percent; at_most and at_least: the value, in
    # the KPI's own unit, as a decimal string (never a float).
    change_percent: int | None = Field(default=None, ge=1, le=1000)
    target: str | None = Field(default=None, pattern=TARGET)
    within_days: int = Field(ge=1, le=90)

    @model_validator(mode="after")
    def _measure(self) -> Self:
        relative = self.direction in ("increase", "decrease")
        if relative and (self.change_percent is None or self.target is not None):
            raise ValueError("an increase or decrease gives change_percent, not a target")
        if not relative and (self.target is None or self.change_percent is not None):
            raise ValueError("at_most and at_least give a target, not change_percent")
        return self


class DecisionIn(BaseModel):
    rationale: str = Field(min_length=10, max_length=2000)
    data_refs: list[str] = Field(min_length=1, max_length=MAX_DATA_REFS)
    expected_outcome: OutcomeIn

    @field_validator("rationale")
    @classmethod
    def _stated(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 10:
            raise ValueError("say why, in at least 10 characters")
        return v

    @field_validator("data_refs")
    @classmethod
    def _refs(cls, v: list[str]) -> list[str]:
        out = list(dict.fromkeys(x.strip() for x in v))
        bad = [x for x in out if not REF.match(x)]
        if bad:
            raise ValueError(
                f"not a data ref: {bad[0]!r} (kpi:, calculation:, observation:, spend: or "
                "ad_campaign: followed by its key or id)"
            )
        return out


class CampaignIn(BaseModel):
    integration_account_id: UUID
    adaptation_id: UUID
    campaign_id: UUID | None = Field(default=None, description="The planning campaign.")
    # The platform keeps the name with the product's tag after it (``ads.tagged``).
    name: str = Field(min_length=1, max_length=MAX_NAME)
    objective: str | None = Field(
        default=None, max_length=60, description="The platform's own; its first by default."
    )
    hypothesis: str = Field(min_length=10, max_length=1000)
    kpi_key: str = Field(min_length=1, max_length=80)
    audience: AudienceIn
    destination_url: str | None = Field(
        default=None, max_length=2000, pattern=r"^https://\S+$", description="Where its ads link."
    )
    budget_kind: Literal["daily", "lifetime"]
    budget_minor: int = Field(gt=0, le=MAX_BUDGET_MINOR)
    currency: str = Field(pattern=r"^[A-Z]{3}$", description="The ad account's currency.")
    first_day: date
    last_day: date
    launch: DecisionIn = Field(description="Why launch it, on what data, expecting what.")


class CampaignChangeIn(BaseModel):
    version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME)
    objective: str | None = Field(default=None, max_length=60)
    hypothesis: str | None = Field(default=None, min_length=10, max_length=1000)
    audience: AudienceIn | None = None
    destination_url: str | None = Field(default=None, max_length=2000, pattern=r"^https://\S+$")
    budget_kind: Literal["daily", "lifetime"] | None = None
    budget_minor: int | None = Field(default=None, gt=0, le=MAX_BUDGET_MINOR)
    first_day: date | None = None
    last_day: date | None = None


@dataclass(frozen=True)
class Check:
    code: str
    passed: bool
    message: str

    def stored(self) -> dict[str, Any]:
        return {"code": self.code, "passed": self.passed, "message": self.message}


def rules_of(row: IntegrationAccount) -> Ads:
    found: Ads | None = integrations.connector_for(row.platform).profile.ads
    if found is None:
        raise ProblemError(422, "not_an_ad_account", f"{row.platform} runs no paid campaigns")
    return found


def most_minor(c: AdCampaign, rules: Ads) -> int:
    """What the campaign could cost by the platform's rules: what launch will reserve."""
    budget = AdBudget(cast("BudgetKind", c.budget_kind), c.budget_minor)
    spend = ad_rules.exposure(rules, budget, c.first_day, c.last_day, c.time_zone, c.currency)
    return int(spend["total_minor"])


def known_kpi(key: str) -> None:
    if key not in registry():
        raise ProblemError(422, "unknown_kpi", f"no KPI {key!r} in the registry")


async def check_refs(session: AsyncSession, brand_id: UUID, refs: list[str]) -> None:
    """Every data ref names something the organization has (row-level security keeps the
    lookups in it); 422 ``unknown_data_ref`` names the first that does not."""
    for ref in refs:
        m = REF.match(ref)
        if m is None:
            raise ProblemError(422, "unknown_data_ref", f"not a data ref: {ref}")
        kind, key = m.group(1), m.group(2)
        if kind == "kpi":
            if key in registry():
                continue
            raise ProblemError(422, "unknown_data_ref", f"no KPI {key!r}", {"ref": ref})
        try:
            ident = UUID(key)
        except ValueError:
            raise ProblemError(
                422, "unknown_data_ref", f"{kind} refs name an id: {ref}", {"ref": ref}
            ) from None
        model: Any = {
            "calculation": MetricCalculation,
            "observation": MetricObservation,
            "spend": SpendRecord,
            "ad_campaign": AdCampaign,
        }[kind]
        row = await session.get(model, ident)
        if row is None or (kind in ("spend", "ad_campaign") and row.brand_id != brand_id):
            raise ProblemError(
                422, "unknown_data_ref", f"no {kind.replace('_', ' ')} {key}", {"ref": ref}
            )


async def _read_account(
    session: AsyncSession, ctx: OrgContext, row: IntegrationAccount
) -> AdAccountRead:
    async def call(connector: Any, account: Any) -> AdAccountRead:
        return await cast("AdsConnector", connector).ad_account(account)

    return await integrations.read(session, ctx, row, call)


def _schedule(first: date, last: date) -> None:
    if last < first:
        raise ProblemError(422, "invalid_schedule", "the last day is before the first")
    if (last - first).days + 1 > MAX_DAYS:
        raise ProblemError(422, "invalid_schedule", f"a campaign runs at most {MAX_DAYS} days")


def _objective(rules: Ads, objective: str | None) -> str:
    chosen = objective or rules.objectives[0]
    if chosen not in rules.objectives:
        raise ProblemError(
            422,
            "unknown_objective",
            f"{rules.name} takes one of {', '.join(rules.objectives)}",
        )
    return chosen


def _budget_kind(rules: Ads, kind: str) -> None:
    if kind not in rules.budget_kinds:
        raise ProblemError(
            422, "budget_kind_not_offered", f"{rules.name} takes no {kind} budget here"
        )


async def run_checks(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    account: IntegrationAccount,
    now: datetime | None = None,
) -> list[Check]:
    """The policy checks a campaign needs passing before it launches."""
    now = now or datetime.now(UTC)
    out: list[Check] = []
    if account.status != "connected":
        out.append(Check("account_active", False, f"the ad account is {account.status}"))
    else:
        read = await _read_account(session, ctx, account)
        out.append(
            Check(
                "account_active",
                read.status == "active",
                "the ad account is active"
                if read.status == "active"
                else f"the platform reports the ad account {read.status}",
            )
        )
    adaptation = await session.get(ChannelAdaptation, c.adaptation_id)
    approved = adaptation is not None and adaptation.status == "approved"
    out.append(
        Check(
            "creative_approved",
            approved,
            "the creative is approved" if approved else "the creative is not approved",
        )
    )
    qa = await creative_qa.passed(session, "channel_adaptation", c.adaptation_id)
    out.append(
        Check(
            "creative_qa_passed",
            qa,
            "the ad content passed its latest quality check"
            if qa
            else "the ad content has not passed its latest quality check",
        )
    )
    ready = await groups.ad_readiness(session, c, rules_of(account))
    out.append(Check("ad_ready", ready.ready, ready.message))
    today = now.astimezone(ZoneInfo(c.time_zone)).date()
    ahead = c.first_day >= today
    out.append(
        Check(
            "starts_ahead",
            ahead,
            f"it starts on {day_label(c.first_day)}"
            if ahead
            else f"its first day, {day_label(c.first_day)}, has already passed",
        )
    )
    return out


def day_label(d: date) -> str:
    """21 Dec 2026: a day as people read it in a check's message."""
    return f"{d.day} {d:%b %Y}"


def _store_checks(c: AdCampaign, checks: list[Check], now: datetime) -> None:
    c.checks = [x.stored() for x in checks]
    c.checked_at = now


async def draft(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, new: CampaignIn
) -> tuple[AdCampaign, AdDecision]:
    """A draft campaign and its proposed launch. 404 for an account, content or planning
    campaign not of this brand; 409 ``integration_not_connected``; 422 ``not_an_ad_account``,
    ``currency_mismatch``, ``unknown_objective``, ``budget_kind_not_offered``,
    ``audience_not_offered``, ``unknown_kpi``, ``invalid_schedule``, ``unknown_data_ref``."""
    await features.require(session, ctx.org_id, "ads")
    if ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person drafts a paid campaign")
    now = datetime.now(UTC)
    account = await integrations.get_account(session, brand_id, new.integration_account_id)
    rules = rules_of(account)
    objective = _objective(rules, new.objective)
    _budget_kind(rules, new.budget_kind)
    _schedule(new.first_day, new.last_day)
    groups.check_audience(rules, new.audience.model_dump())
    known_kpi(new.kpi_key)
    known_kpi(new.launch.expected_outcome.kpi_key)
    await check_refs(session, brand_id, new.launch.data_refs)
    await adaptations.get(session, brand_id, new.adaptation_id)
    if new.campaign_id is not None:
        planned = await session.get(Campaign, new.campaign_id)
        if planned is None or planned.brand_id != brand_id:
            raise not_found("campaign")
    read = await _read_account(session, ctx, account)
    if read.currency != new.currency:
        raise ProblemError(
            422,
            "currency_mismatch",
            f"the ad account spends in {read.currency}, not {new.currency}",
        )
    c = AdCampaign(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        integration_account_id=account.id,
        channel=account.channel,
        adaptation_id=new.adaptation_id,
        campaign_id=new.campaign_id,
        name=new.name.strip(),
        objective=objective,
        hypothesis=new.hypothesis.strip(),
        kpi_key=new.kpi_key,
        audience=new.audience.model_dump(),
        destination_url=new.destination_url,
        budget_kind=new.budget_kind,
        budget_minor=new.budget_minor,
        currency=read.currency,
        first_day=new.first_day,
        last_day=new.last_day,
        time_zone=read.time_zone,
        status="draft",
        campaign_key=f"ad-{uuid7()}",
        checks=[],
        checked_at=now,
        data_realm=account.data_realm,
        version=1,
        created_by=ctx.user_id,
    )
    session.add(c)
    await session.flush()
    _store_checks(c, await run_checks(session, ctx, c, account, now), now)
    decision = AdDecision(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        ad_campaign_id=c.id,
        kind="launch",
        change={},
        rationale=new.launch.rationale,
        data_refs=new.launch.data_refs,
        expected_outcome=new.launch.expected_outcome.model_dump(exclude_none=True),
        status="proposed",
        proposed_by_type="user",
        proposed_by_ref=str(ctx.user_id),
    )
    session.add(decision)
    await session.flush()
    await session.refresh(c)
    await session.refresh(decision)
    await audit.record(
        session,
        ctx,
        "ads.campaign.drafted",
        "ad_campaign",
        c.id,
        {
            "integration_account_id": str(account.id),
            "adaptation_id": str(c.adaptation_id),
            "budget_kind": c.budget_kind,
            "budget_minor": c.budget_minor,
            "currency": c.currency,
            "first_day": c.first_day.isoformat(),
            "last_day": c.last_day.isoformat(),
            "most_minor": most_minor(c, rules),
            "launch_decision_id": str(decision.id),
        },
    )
    return c, decision


async def get(session: AsyncSession, brand_id: UUID, campaign_id: UUID) -> AdCampaign:
    c = await session.get(AdCampaign, campaign_id)
    if c is None or c.brand_id != brand_id:
        raise not_found("ad campaign")
    return c


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[AdCampaign]:
    q = select(AdCampaign).where(AdCampaign.brand_id == brand_id)
    if status is not None:
        q = q.where(AdCampaign.status == status)
    rows = await session.scalars(
        q.order_by(AdCampaign.created_at.desc(), AdCampaign.id.desc()).limit(limit).offset(offset)
    )
    return list(rows)


async def decisions(session: AsyncSession, campaign_id: UUID) -> list[AdDecision]:
    rows = await session.scalars(
        select(AdDecision)
        .where(AdDecision.ad_campaign_id == campaign_id)
        .order_by(AdDecision.created_at, AdDecision.id)
    )
    return list(rows)


async def spend(session: AsyncSession, c: AdCampaign) -> list[SpendRecord]:
    """What the platform reported the campaign spent, day by day (none before launch)."""
    if c.platform_ref is None:
        return []
    return await spend_ledger.of_campaign(session, c.integration_account_id, c.platform_ref)


async def locked_draft(
    session: AsyncSession, brand_id: UUID, campaign_id: UUID, version: int
) -> AdCampaign:
    c = await get(session, brand_id, campaign_id)
    await session.refresh(c, with_for_update=True)
    if c.status != "draft":
        raise ProblemError(409, "not_a_draft", f"the campaign is {c.status}")
    if c.version != version:
        raise ProblemError(
            409,
            "version_conflict",
            "the campaign changed since it was read",
            {"version": c.version},
        )
    return c


async def change(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    body: CampaignChangeIn,
) -> AdCampaign:
    """Change a draft; its checks run again. 409 ``not_a_draft``, ``version_conflict``."""
    c = await locked_draft(session, brand_id, campaign_id, body.version)
    account = await integrations.get_account(session, brand_id, c.integration_account_id)
    rules = rules_of(account)
    before = {"budget_kind": c.budget_kind, "budget_minor": c.budget_minor}
    if body.objective is not None:
        c.objective = _objective(rules, body.objective)
    if body.budget_kind is not None:
        _budget_kind(rules, body.budget_kind)
        c.budget_kind = body.budget_kind
    first, last = body.first_day or c.first_day, body.last_day or c.last_day
    _schedule(first, last)
    c.first_day, c.last_day = first, last
    if body.name is not None:
        c.name = body.name.strip()
    if body.hypothesis is not None:
        c.hypothesis = body.hypothesis.strip()
    if body.audience is not None:
        groups.check_audience(rules, body.audience.model_dump())
        c.audience = body.audience.model_dump()
    if body.destination_url is not None:
        c.destination_url = body.destination_url
    if body.budget_minor is not None:
        c.budget_minor = body.budget_minor
    c.version += 1
    now = datetime.now(UTC)
    _store_checks(c, await run_checks(session, ctx, c, account, now), now)
    await session.flush()
    await session.refresh(c)
    await audit.record(
        session,
        ctx,
        "ads.campaign.changed",
        "ad_campaign",
        c.id,
        {
            "version": c.version,
            "before": before,
            "after": {"budget_kind": c.budget_kind, "budget_minor": c.budget_minor},
            "first_day": c.first_day.isoformat(),
            "last_day": c.last_day.isoformat(),
        },
    )
    return c


async def recheck(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, campaign_id: UUID
) -> AdCampaign:
    """Run a draft's policy checks again (the creative was approved since, say)."""
    c = await get(session, brand_id, campaign_id)
    if c.status != "draft":
        raise ProblemError(409, "not_a_draft", f"the campaign is {c.status}")
    account = await integrations.get_account(session, brand_id, c.integration_account_id)
    now = datetime.now(UTC)
    _store_checks(c, await run_checks(session, ctx, c, account, now), now)
    await session.flush()
    await session.refresh(c)
    return c


async def cancel(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, campaign_id: UUID, version: int
) -> AdCampaign:
    """Drop a draft. Its proposed decisions are withdrawn; nothing is deleted."""
    c = await locked_draft(session, brand_id, campaign_id, version)
    now = datetime.now(UTC)
    c.status, c.cancelled_at = "cancelled", now
    c.version += 1
    for d in await decisions(session, c.id):
        if d.status == "proposed":
            d.status = "withdrawn"
    await session.flush()
    await session.refresh(c)
    await audit.record(
        session, ctx, "ads.campaign.cancelled", "ad_campaign", c.id, {"version": c.version}
    )
    return c
