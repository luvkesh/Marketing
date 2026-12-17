"""The sufficiency gate (backlog 8.2.1, AUTONOMY_POLICY.md §5, P8 exit criterion 1).

Every optimization step runs it first. Deterministic code, no model (constraint 3). It
passes only when all of these hold:

- **data**, per arm: at least ``min_impressions`` impressions, and ``min_conversions``
  conversions, or ``min_clicks`` clicks for a traffic objective (``TRAFFIC_OBJECTIVES``);
- **learning**: the platform's learning period (``ad_campaign.learning_until``) is over;
- **cooling-off**: no earlier decision on the same entity within ``cooling_off_hours``,
  unless the step is a safety pause (``pause``; stopping is never slowed). An earlier
  decision counts once it was asked of the gateway (requested, executed or evaluated),
  its launch included; an earlier pause starts no cooling-off: it is a safety action.

Otherwise it gives ``insufficient_data`` listing each requirement not met with what it has
and what it needs (and how much more). Missing is not zero: a count the platform never
reported, an unknown learning period, is ``unavailable`` with the reason, and an
unavailable requirement never passes.

The thresholds are the organization's (``optimization_threshold``) within the platform's
bounds (``models.BOUNDS``); an organization without its own uses the platform minimums.
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import DECISION_KINDS, AdCampaign, AdDecision
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.integrations.models import IntegrationAccount
from mos.measurement import ads as ad_numbers
from mos.optimization.models import BOUNDS, OptimizationThreshold

METHOD: Final = "sufficiency_gate@1"
THRESHOLDS_SET: Final = "optimization.thresholds.set"
# Objectives judged by clicks rather than conversions (Meta's traffic objective; Google's
# campaign types say nothing of it and are judged by conversions).
TRAFFIC_OBJECTIVES: Final = frozenset({"OUTCOME_TRAFFIC"})
# Changes the gate is asked about; a pause is the safety action.
CHANGES: Final = tuple(k for k in DECISION_KINDS if k != "launch")
SAFETY_CHANGES: Final = frozenset({"pause"})
# Decisions that ran or are running; a proposal nobody asked for changes nothing yet.
CHANGED: Final = ("requested", "executed", "evaluated")

Status = Literal["met", "short", "unavailable"]


@dataclass(frozen=True)
class Thresholds:
    min_impressions: int
    min_conversions: int
    min_clicks: int
    cooling_off_hours: int

    def as_json(self) -> dict[str, int]:
        return asdict(self)


PLATFORM_MINIMUMS: Final = Thresholds(**{k: low for k, (low, _) in BOUNDS.items()})
PLATFORM_MAXIMUMS: Final = Thresholds(**{k: high for k, (_, high) in BOUNDS.items()})


@dataclass(frozen=True)
class Count:
    """A reported count; ``value`` None when it was not reported (never 0)."""

    value: int | None
    reason: str | None = None
    days_reported: int = 0
    days: int = 0


@dataclass(frozen=True)
class Arm:
    name: str
    impressions: Count
    conversions: Count
    clicks: Count


@dataclass(frozen=True)
class Requirement:
    code: Literal["impressions", "conversions", "clicks", "learning_period", "cooling_off"]
    status: Status
    have: int | None
    need: int | None
    unit: Literal["impressions", "conversions", "clicks", "hours"] | None
    more_needed: int | None = None
    arm: str | None = None
    until: datetime | None = None
    ref: str | None = None
    reason: str | None = None

    def as_json(self) -> dict[str, Any]:
        out = asdict(self)
        out["until"] = self.until.isoformat() if self.until else None
        return out


@dataclass(frozen=True)
class GateResult:
    status: Literal["passed", "insufficient_data"]
    requirements: list[Requirement]
    thresholds: Thresholds
    traffic: bool
    change: str
    checked_at: datetime
    method: str = METHOD
    data_realm: str | None = None
    missing: list[Requirement] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == "passed"


def _count(
    code: Literal["impressions", "conversions", "clicks"], arm: str, c: Count, need: int
) -> Requirement:
    if c.value is None:
        why = c.reason or f"No {code} were reported."
        return Requirement(code, "unavailable", None, need, code, arm=arm, reason=why)
    if c.value >= need:
        return Requirement(code, "met", c.value, need, code, arm=arm, reason=c.reason)
    return Requirement(
        code, "short", c.value, need, code, more_needed=need - c.value, arm=arm, reason=c.reason
    )


def _learning(learning_until: datetime | None, now: datetime) -> Requirement:
    if learning_until is None:
        why = "The campaign has not launched, so its learning period is not known."
        return Requirement("learning_period", "unavailable", None, None, None, reason=why)
    if learning_until > now:
        left = -(-int((learning_until - now).total_seconds()) // 3600)
        why = "The platform is still learning how to deliver it."
        return Requirement(
            "learning_period", "short", None, None, "hours", left, until=learning_until, reason=why
        )
    return Requirement("learning_period", "met", None, None, None, until=learning_until)


def _cooling(
    change: str, last: tuple[str, datetime] | None, hours: int, now: datetime
) -> Requirement:
    if change in SAFETY_CHANGES:
        why = "A pause is a safety action: no cooling-off applies."
        return Requirement("cooling_off", "met", None, hours, "hours", reason=why)
    if last is None:
        return Requirement("cooling_off", "met", None, hours, "hours")
    ref, at = last
    since = max(int((now - at).total_seconds()) // 3600, 0)
    until = at + timedelta(hours=hours)
    if until <= now:
        return Requirement("cooling_off", "met", since, hours, "hours", until=until, ref=ref)
    left = -(-int((until - now).total_seconds()) // 3600)
    why = "The same campaign was changed recently; its effect is not in the numbers yet."
    return Requirement(
        "cooling_off", "short", since, hours, "hours", left, until=until, ref=ref, reason=why
    )


def judge(
    arms: Sequence[Arm],
    thresholds: Thresholds,
    *,
    traffic: bool,
    learning_until: datetime | None,
    last_change: tuple[str, datetime] | None,
    change: str,
    now: datetime,
    data_realm: str | None = None,
) -> GateResult:
    """The gate over stored inputs (pure: the same inputs give the same result)."""
    reqs: list[Requirement] = []
    if not arms:
        why = "There is no arm to judge."
        reqs.append(Requirement("impressions", "unavailable", None, None, None, reason=why))
    for a in arms:
        reqs.append(_count("impressions", a.name, a.impressions, thresholds.min_impressions))
        if traffic:
            reqs.append(_count("clicks", a.name, a.clicks, thresholds.min_clicks))
        else:
            reqs.append(_count("conversions", a.name, a.conversions, thresholds.min_conversions))
    reqs.append(_learning(learning_until, now))
    reqs.append(_cooling(change, last_change, thresholds.cooling_off_hours, now))
    missing = [r for r in reqs if r.status != "met"]
    return GateResult(
        "insufficient_data" if missing else "passed",
        reqs,
        thresholds,
        traffic,
        change,
        now,
        data_realm=data_realm,
        missing=missing,
    )


# The organization's thresholds.


async def thresholds(session: AsyncSession) -> tuple[Thresholds, OptimizationThreshold | None]:
    """The organization's thresholds, and its row (None: the platform minimums)."""
    row = await session.scalar(select(OptimizationThreshold))
    if row is None:
        return PLATFORM_MINIMUMS, None
    return (
        Thresholds(row.min_impressions, row.min_conversions, row.min_clicks, row.cooling_off_hours),
        row,
    )


async def set_thresholds(
    session: AsyncSession, ctx: OrgContext, new: Thresholds
) -> OptimizationThreshold:
    """Set the organization's thresholds (audited). Never below the platform minimums."""
    if ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person sets the optimization thresholds")
    for name, value in new.as_json().items():
        low, high = BOUNDS[name]
        if value < low:
            raise ProblemError(
                422,
                "below_platform_minimum",
                f"{name} may not be below the platform minimum of {low}",
                {"field": name, "minimum": low, "given": value},
            )
        if value > high:
            raise ProblemError(
                422,
                "above_platform_maximum",
                f"{name} may not be above the platform maximum of {high}",
                {"field": name, "maximum": high, "given": value},
            )
    row = await session.scalar(select(OptimizationThreshold).with_for_update())
    before = None
    if row is None:
        row = OptimizationThreshold(
            organization_id=ctx.org_id, updated_by=ctx.user_id, **new.as_json()
        )
        session.add(row)
    else:
        before = Thresholds(
            row.min_impressions, row.min_conversions, row.min_clicks, row.cooling_off_hours
        ).as_json()
        for name, value in new.as_json().items():
            setattr(row, name, value)
        row.updated_by = ctx.user_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        THRESHOLDS_SET,
        "optimization_threshold",
        row.id,
        {"before": before, "after": new.as_json()},
    )
    return row


# The gate for one paid campaign.


async def _last_change(session: AsyncSession, campaign_id: UUID) -> tuple[str, datetime] | None:
    """The newest decision that changed (or is changing) the campaign, pauses aside."""
    at = func.coalesce(AdDecision.executed_at, AdDecision.requested_at, AdDecision.created_at)
    row = (
        await session.execute(
            select(AdDecision.id, at)
            .where(
                AdDecision.ad_campaign_id == campaign_id,
                AdDecision.status.in_(CHANGED),
                AdDecision.kind.not_in(sorted(SAFETY_CHANGES)),
            )
            .order_by(at.desc(), AdDecision.id.desc())
            .limit(1)
        )
    ).first()
    return None if row is None else (f"ad_decision:{row[0]}", row[1])


def _counts(totals: dict[str, ad_numbers.CampaignTotal], key: str) -> Count:
    t = totals.get(key)
    if t is None:
        return Count(None, f"No {key} were read.")
    return Count(t.value, t.reason, t.days_reported, t.days)


async def check_campaign(
    session: AsyncSession,
    brand_id: UUID,
    campaign_id: UUID,
    change: str,
    now: datetime | None = None,
) -> GateResult:
    """The gate for a change to one paid campaign: one arm, its days from the first to
    yesterday in the ad account's time zone."""
    if change not in CHANGES:
        raise ProblemError(422, "validation_failed", f"change is one of {', '.join(CHANGES)}")
    now = now or datetime.now(UTC)
    c = await session.get(AdCampaign, campaign_id)
    if c is None or c.brand_id != brand_id:
        raise ProblemError(404, "not_found", "ad campaign not found")
    account = await session.get(IntegrationAccount, c.integration_account_id)
    limits, _ = await thresholds(session)
    traffic = c.objective in TRAFFIC_OBJECTIVES
    keys = ("impressions", "conversions", "clicks")
    yesterday = now.astimezone(ZoneInfo(c.time_zone)).date() - timedelta(days=1)
    last_day = min(yesterday, c.last_day)
    if c.platform_ref is None:
        why = "The campaign has not launched: the platform has reported nothing for it."
        arm = Arm("campaign", Count(None, why), Count(None, why), Count(None, why))
    elif account is None or account.data_source_id is None:
        why = "The ad account's numbers are not stored here."
        arm = Arm("campaign", Count(None, why), Count(None, why), Count(None, why))
    else:
        totals = await ad_numbers.campaign_totals(
            session,
            brand_id,
            data_source_id=account.data_source_id,
            campaign_ref=c.platform_ref,
            metric_keys=keys,
            first=c.first_day,
            last=last_day,
        )
        arm = Arm(
            c.platform_ref,
            _counts(totals, "impressions"),
            _counts(totals, "conversions"),
            _counts(totals, "clicks"),
        )
    return judge(
        [arm],
        limits,
        traffic=traffic,
        learning_until=c.learning_until,
        last_change=await _last_change(session, c.id),
        change=change,
        now=now,
        data_realm=c.data_realm,
    )
