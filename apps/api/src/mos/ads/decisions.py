"""Changes to a running paid campaign as decisions (backlog 7.4.3: pause, resume, budget,
creative and audience).

A person with ``ads.manage`` decides to pause an active campaign or to turn a paused one on
again. Like its launch, the decision states why (a rationale), what it rests on (data refs
that exist in the organization) and what it expects of a KPI within a number of days; one
without them is refused (422). The Action Gateway decides at once, as that person
(``ads.pause``, a safety action no pause refuses, or ``ads.resume``, which a pause does
refuse), and the AdDecision workflow runs it through the connector worker: the platform's
campaign is changed and read back, and only a campaign that reads as asked counts. The
decision is then ``executed``, with the first day its outcome may be judged
(``evaluate_after``: the day it ran plus ``within_days``); the campaign is ``paused`` or
``active`` again.

One change is in flight per campaign (409 ``decision_in_flight``; a partial unique index
too). A lost answer is asked again as a new request, and the worker reads the campaign
before it sends anything (``reconcile``); a pause or resume holds no budget, so asking
again cannot hold anything twice. A resume states no new spend: the launch's reservation
still holds the campaign's days. What stops a decision leaves the campaign as it was, with
the decision ``rejected`` (the gateway or an approver) or ``failed`` (the platform, or no
answer after five attempts) and its reason.

A budget change (``ads.budget_change``, not while the platform learns) states the new
budget; the engine writes the rest from the platform's rules (``payload_of``). It applies
from the account's today (the campaign's first day if it has not started) to its last day
and reserves the most the new budget can spend then; that reservation replaces the
launch's (``spend.replaces_from``, ``mos.budget.ledger``), so a raise holds only what it
adds and a cut frees room once the platform says it ran. On the change day a daily budget
counts the larger of the old and the new budget (``_daily_spend``): a raise counts from
today; a cut on a running day applies from tomorrow and keeps today in the old
reservation, so it must run today: its hold lapses at midnight in the account's time zone
(``spend.run_by``), and the decision fails (decide again). A new total budget bounds the
whole campaign and replaces the old one from its first day.
``payload.budget.change_percent`` (the size of the change, rounded up) is there for policy
rules. A lost answer is found by reading the
campaign before anything is sent again (``execution.settle``), so its hold is never held
twice.

A creative swap (``ads.creative_swap``) puts a new ad with other approved creative (its QA
passed) in the campaign's ad group and pauses the one it replaces: Meta's ad creatives take
no new content once made, so a new creative is a new ad. An audience change
(``ads.audience_change``) replaces the ad group's whole audience, refused where the
platform does not take it. Neither is made while the platform learns, and neither spends
anything new: the campaign's budget and cap stay as its launch reserved them, so neither
states a spend (like a resume). Each is read back on the platform; what it read is stored
(``groups.record``): the new ad is the decision's, and the old one names it.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final, Literal, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import budget_stops, campaigns, groups, launch
from mos.ads import routine as ad_routine
from mos.ads.models import MAX_BUDGET_MINOR, AdCampaign, AdDecision, Advertisement
from mos.audit import service as audit
from mos.connectors import ads as ad_rules
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import (
    AdBudget,
    AdCampaignRead,
    Ads,
    AdsConnector,
    BudgetKind,
    ExecutionResult,
    Verification,
)
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.storage import ObjectStore
from mos.creative import adaptations
from mos.creative import qa as creative_qa
from mos.governance import execution, routine
from mos.governance import service as gateway
from mos.governance.gateway import Requester
from mos.governance.models import ActionExecution, ActionRequest
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox

ACTIONS: Final = {
    "pause": ad_rules.PAUSE,
    "resume": ad_rules.RESUME,
    "budget_change": ad_rules.BUDGET,
    "creative_swap": ad_rules.CREATIVE,
    "audience_change": ad_rules.AUDIENCE,
}
# Changes to an ad group: they spend nothing new (the campaign's budget and cap stay as
# its launch reserved them) and are not made while the platform learns.
GROUP_KINDS: Final = frozenset({"creative_swap", "audience_change"})
REQUESTED: Final = "ads.decision.requested"
MAX_ATTEMPTS: Final = 5
RATE_LIMIT_FLOOR: Final = 30.0
UNKNOWN_WAIT: Final = 30.0


class DecisionChangeIn(campaigns.DecisionIn):
    kind: Literal["pause", "resume", "budget_change", "creative_swap", "audience_change"]
    version: int = Field(ge=1, description="The campaign's version read.")
    budget_minor: int | None = Field(
        default=None,
        gt=0,
        le=MAX_BUDGET_MINOR,
        description="A budget change: the new budget, of the campaign's kind (daily or total).",
    )
    adaptation_id: UUID | None = Field(
        default=None, description="A creative swap: the approved creative its new ad shows."
    )
    audience: campaigns.AudienceIn | None = Field(
        default=None, description="An audience change: the ad group's whole new audience."
    )


@dataclass(frozen=True)
class DecisionAttempt:
    # The decision's status, or awaiting_approval while it waits for one.
    status: str
    retry_after_seconds: float | None = None
    final: bool = False


def state_of(d: AdDecision) -> DecisionAttempt:
    return DecisionAttempt(d.status, final=d.status != "requested")


def attempt_key(d: AdDecision) -> str:
    """The idempotency key of the decision's newest gateway request."""
    return f"ad-decision:{d.id}:{d.requests}"


def _today(c: AdCampaign) -> date:
    return datetime.now(UTC).astimezone(ZoneInfo(c.time_zone)).date()


def change_percent(previous: int, new: int) -> int:
    """The size of a budget change in percent of the old budget, rounded up."""
    return -(-abs(new - previous) * 100 // previous)


def payload_of(c: AdCampaign, d: AdDecision, rules: Ads, today: date) -> dict[str, Any]:
    """The decision's action in the product's own shape (``mos.connectors.ads``)."""
    if d.kind != "budget_change":
        return {"campaign_ref": c.platform_ref}
    previous, new = int(d.change["previous_minor"]), int(d.change["budget_minor"])
    budget = AdBudget(cast("BudgetKind", c.budget_kind), new)
    first = max(today, c.first_day)
    if budget.kind == "lifetime":
        # A total bounds every day of the campaign: it replaces the old one from the first.
        spend = ad_rules.exposure(rules, budget, c.first_day, c.last_day, c.time_zone, c.currency)
        spend["replaces_from"] = c.first_day.isoformat()
    else:
        first, spend = _daily_spend(rules, c, budget, previous, today)
    return {
        "campaign_ref": c.platform_ref,
        "budget": {
            "kind": budget.kind,
            "amount_minor": new,
            "previous_minor": previous,
            "change_percent": change_percent(previous, new),
        },
        "first_day": first.isoformat(),
        "last_day": c.last_day.isoformat(),
        "time_zone": c.time_zone,
        "spend": spend,
    }


def _daily_spend(
    rules: Ads, c: AdCampaign, budget: AdBudget, previous: int, today: date
) -> tuple[date, dict[str, Any]]:
    """The first day a new daily budget applies and what it reserves (owner, 2026-12-23: the
    change day counts the larger of the old and the new budget, never both).

    On the change day the platform spends at most the larger of the two, so that budget
    alone counts it. A raise (or a cut before the campaign starts) reserves from the change
    day and replaces the old reservation from it. A cut on a day already running leaves
    that day to the old reservation and applies from the next; it must run before then
    (``run_by``), or the old budget would have run on a day only the new one counts. A cut
    made on the last day has no next day: both count that day, as before.
    """
    first = max(today, c.first_day)
    started = today >= c.first_day
    new = budget.amount_minor
    if new < previous and started and first < c.last_day:
        first += timedelta(days=1)
        spend = ad_rules.exposure(rules, budget, first, c.last_day, c.time_zone, c.currency)
        spend["replaces_from"] = spend["run_by"] = first.isoformat()
        return first, spend
    spend = ad_rules.exposure(rules, budget, first, c.last_day, c.time_zone, c.currency)
    if new >= previous:
        spend["replaces_from"] = first.isoformat()
    elif not started:
        # Nothing has run yet: the cut replaces the launch from its first day, if it runs
        # before that day starts.
        spend["replaces_from"] = spend["run_by"] = first.isoformat()
    return first, spend


async def group_payload(session: AsyncSession, c: AdCampaign, d: AdDecision) -> dict[str, Any]:
    """A creative swap's or audience change's action (``mos.connectors.ads``)."""
    out: dict[str, Any] = {"campaign_ref": c.platform_ref, "ad_group_ref": d.change["ad_group_ref"]}
    if d.kind == "audience_change":
        return out | {"audience": d.change["audience"]}
    creative = await groups.creative_of(session, c, UUID(d.change["adaptation_id"]))
    return out | {
        "replaces_ref": d.change["replaces_ref"],
        "ad": {"key": d.change["ad_key"], "name": c.name, "creative": creative},
    }


async def _event(
    session: AsyncSession, ctx: OrgContext, c: AdCampaign, d: AdDecision, kind: str
) -> None:
    body: dict[str, Any] = {
        "ad_campaign_id": str(c.id),
        "kind": d.kind,
        "status": d.status,
        "campaign_status": c.status,
        "action_request_id": str(d.action_request_id) if d.action_request_id else None,
        "reason": d.reason,
    }
    await audit.record(session, ctx, kind, "ad_decision", d.id, body)
    await outbox.emit(session, ctx, kind, "ad_decision", d.id, body, brand_id=c.brand_id)


async def routine_of(session: AsyncSession, c: AdCampaign, d: AdDecision) -> bool:
    """Whether the decision is routine for an agent at L4 (``mos.governance.routine``): only
    a budget change can be, within the limit per 24 hours with the campaign's other budget
    changes asked for, run or judged in them. It matters only when an agent asks."""
    if d.kind != "budget_change":
        return False
    now = datetime.now(UTC)
    earlier = await session.scalars(
        select(AdDecision).where(
            AdDecision.ad_campaign_id == c.id,
            AdDecision.id != d.id,
            AdDecision.kind == "budget_change",
            AdDecision.status.in_(("requested", "executed", "evaluated")),
            AdDecision.requested_at > now - routine.BUDGET_WINDOW,
        )
    )
    steps = [
        routine.BudgetStep(
            e.requested_at, int(e.change["previous_minor"]), int(e.change["budget_minor"])
        )
        for e in earlier
        if e.requested_at is not None
    ]
    previous, new = int(d.change["previous_minor"]), int(d.change["budget_minor"])
    return routine.budget_change_routine(steps, previous, new, now)


async def _ask(
    session: AsyncSession,
    person: OrgContext,
    c: AdCampaign,
    d: AdDecision,
    account: IntegrationAccount,
) -> ActionRequest:
    """A new gateway request for the decision, asked as the person who decided."""
    d.requests += 1
    target = launch.target_of(c, account) | {"ad_decision_id": str(d.id)}
    rules = campaigns.rules_of(account)
    payload = (
        await group_payload(session, c, d)
        if d.kind in GROUP_KINDS
        else payload_of(c, d, rules, _today(c))
    )
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=c.brand_id,
            action_type=ACTIONS[d.kind],
            department=launch.DEPARTMENT,
            idempotency_key=attempt_key(d),
            payload=payload,
            channel=c.channel,
            target_ref=target,
        ),
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
        routine=await routine_of(session, c, d),
    )
    d.action_request_id = submitted.request.id
    await session.flush()
    return submitted.request


async def _ask_as_agent(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    d: AdDecision,
    account: IntegrationAccount,
) -> ActionRequest:
    """A new gateway request for a decision the optimization engine asked for itself
    (backlog 8.4.1), asked as that agent with its routine rule checked here in code
    (``mos.ads.routine``): at L4 a routine one runs, anything else waits for a person."""
    d.requests += 1
    target = launch.target_of(c, account) | {"ad_decision_id": str(d.id)}
    rules = campaigns.rules_of(account)
    action_type = ACTIONS[d.kind]
    submitted = await gateway.submit(
        session,
        OrgContext(ctx.org_id, "system", None),
        gateway.ActionRequestIn(
            brand_id=c.brand_id,
            action_type=action_type,
            department=launch.DEPARTMENT,
            idempotency_key=attempt_key(d),
            payload=payload_of(c, d, rules, _today(c)),
            channel=c.channel,
            target_ref=target,
        ),
        Requester("agent", d.proposed_by_ref),
        integrations=integrations.AccountIntegrations(),
        delegations=ad_routine.EngineDelegations(),
        routine=await ad_routine.of(session, c, d, action_type, None),
    )
    d.action_request_id = submitted.request.id
    await session.flush()
    return submitted.request


async def request_as_agent(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    *,
    kind: Literal["pause", "budget_change"],
    budget_minor: int | None,
    rationale: str,
    data_refs: list[str],
    expected_outcome: dict[str, Any],
    source: dict[str, Any],
) -> AdDecision:
    """The optimization engine asks for a pause or a budget change itself (backlog 8.4.1):
    the same checks as a person's decision, then the gateway decides as the agent
    ``mos.ads.routine.ENGINE``. ``source`` names the optimization decision it comes from
    and is kept in ``change``, so the routine rule can be checked again on every request.
    409 as ``request``; one the gateway refuses is ``rejected``."""
    _can(c, kind, budget_minor)
    if await _in_flight(session, c) is not None:
        raise ProblemError(409, "decision_in_flight", "another change to it is still running")
    account = await integrations.get_account(session, c.brand_id, c.integration_account_id)
    if account.status != "connected":
        raise ProblemError(
            409,
            "integration_not_connected",
            f"the {account.display_name} account is {account.status}",
        )
    change: dict[str, Any] = {"source": source}
    if budget_minor is not None:
        change |= {
            "budget_kind": c.budget_kind,
            "previous_minor": c.budget_minor,
            "budget_minor": budget_minor,
        }
    d = AdDecision(
        organization_id=ctx.org_id,
        brand_id=c.brand_id,
        ad_campaign_id=c.id,
        kind=kind,
        change=change,
        rationale=rationale,
        data_refs=data_refs,
        expected_outcome=expected_outcome,
        status="requested",
        proposed_by_type="agent",
        proposed_by_ref=ad_routine.ENGINE,
        requested_by=None,
        requested_at=datetime.now(UTC),
    )
    session.add(d)
    await session.flush()
    asked = await _ask_as_agent(session, ctx, c, d, account)
    if asked.decision == "deny":
        await _stopped(session, ctx, c, d, "rejected", _refusal(asked))
    else:
        await _event(session, ctx, c, d, REQUESTED)
    await session.refresh(d)
    return d


async def _stopped(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    d: AdDecision,
    outcome: Literal["rejected", "failed"],
    reason: str,
) -> None:
    """The campaign stays as it was; the decision keeps why it stopped."""
    d.status, d.reason = outcome, reason[:1000]
    await session.flush()
    await _event(session, ctx, c, d, f"ads.decision.{outcome}")


async def _executed(session: AsyncSession, ctx: OrgContext, c: AdCampaign, d: AdDecision) -> None:
    now = datetime.now(UTC)
    d.status, d.reason, d.executed_at = "executed", None, now
    within = int(d.expected_outcome.get("within_days", 0))
    d.evaluate_after = _today(c) + timedelta(days=within)
    data: dict[str, object] = {}
    if d.kind == "pause":
        c.status, c.reason = "paused", f"Paused: {d.rationale}"[:1000]
        kind = "ads.campaign.paused"
    elif d.kind == "resume":
        c.status, c.reason = "active", None
        kind = "ads.campaign.resumed"
    elif d.kind == "creative_swap":
        data = {"adaptation_id": d.change["adaptation_id"], "replaces": d.change["replaces_ad_id"]}
        kind = "ads.campaign.creative_swapped"
    elif d.kind == "audience_change":
        data = {"audience": d.change["audience"]}
        kind = "ads.campaign.audience_changed"
    else:
        data = {"previous_minor": c.budget_minor, "budget_minor": d.change["budget_minor"]}
        c.budget_minor = int(d.change["budget_minor"])
        kind = "ads.campaign.budget_changed"
    c.version += 1
    await session.flush()
    await _event(session, ctx, c, d, "ads.decision.executed")
    await launch.event(session, ctx, c, kind, decision_id=str(d.id), **data)


def _refusal(asked: ActionRequest) -> str:
    reasons = "; ".join(str(r.get("message")) for r in asked.reasons)
    return f"Your controls stopped it: {reasons}"


async def _in_flight(session: AsyncSession, c: AdCampaign) -> AdDecision | None:
    found: AdDecision | None = await session.scalar(
        select(AdDecision).where(
            AdDecision.ad_campaign_id == c.id,
            AdDecision.kind != "launch",
            AdDecision.status == "requested",
        )
    )
    return found


def _can(
    c: AdCampaign,
    kind: str,
    budget_minor: int | None,
    adaptation_id: UUID | None = None,
    audience: "campaigns.AudienceIn | None" = None,
) -> None:
    if (kind == "budget_change") != (budget_minor is not None):
        raise ProblemError(
            422,
            "validation_failed",
            "a budget change states budget_minor, and only a budget change does",
        )
    if (kind == "creative_swap") != (adaptation_id is not None):
        raise ProblemError(
            422,
            "validation_failed",
            "a creative swap states adaptation_id, and only a creative swap does",
        )
    if (kind == "audience_change") != (audience is not None):
        raise ProblemError(
            422,
            "validation_failed",
            "an audience change states audience, and only an audience change does",
        )
    if kind in GROUP_KINDS:
        if c.status not in ("active", "paused"):
            raise ProblemError(
                409, "not_running", f"only a running campaign's ads change; it is {c.status}"
            )
        if c.last_day < _today(c):
            raise ProblemError(409, "campaign_ended", "the campaign's last day has passed")
    if kind == "budget_change":
        if c.status not in ("active", "paused"):
            raise ProblemError(
                409, "not_running", f"only a running campaign's budget changes; it is {c.status}"
            )
        if c.last_day < _today(c):
            raise ProblemError(409, "campaign_ended", "the campaign's last day has passed")
        if budget_minor == c.budget_minor:
            raise ProblemError(422, "budget_unchanged", "that is the budget it has")
    if kind == "pause":
        if c.status != "active":
            raise ProblemError(
                409, "not_active", f"only an active campaign is paused; it is {c.status}"
            )
        if c.last_day < _today(c):
            raise ProblemError(409, "campaign_ended", "the campaign's last day has passed")
    if kind == "resume":
        if c.status != "paused":
            raise ProblemError(
                409, "not_paused", f"only a paused campaign is resumed; it is {c.status}"
            )
        if c.last_day < _today(c):
            raise ProblemError(409, "campaign_ended", "the campaign's last day has passed")
    launch.changeable(c, kind)


async def _group_change(
    session: AsyncSession, brand_id: UUID, c: AdCampaign, body: DecisionChangeIn, rules: Ads
) -> dict[str, Any]:
    """What a creative swap or an audience change changes, checked before it is asked."""
    made = await groups.of_campaign(session, c.id)
    found = next(((g, ads) for g, ads in made if g.status != "removed"), None)
    if found is None:
        raise ProblemError(
            409, "no_ad_group", "the campaign has no ad group made here (none was built for it)"
        )
    group, listed = found
    out: dict[str, Any] = {"ad_group_id": str(group.id), "ad_group_ref": group.platform_ref}
    if body.audience is not None:
        groups.check_audience(rules, body.audience.model_dump())
        audience = groups.stored(body.audience.model_dump())
        if audience == groups.stored(group.audience):
            raise ProblemError(422, "audience_unchanged", "that is the audience it reaches now")
        return out | {"audience": audience, "previous": dict(group.audience)}
    assert body.adaptation_id is not None  # noqa: S101 (_can)
    if c.objective not in rules.ad_objectives:
        raise ProblemError(
            409, "ads_not_built", f"{rules.name} ads for {c.objective} are not made here yet"
        )
    current = next((a for a in reversed(listed) if a.replaced_by_id is None), None)
    if current is None:
        raise ProblemError(409, "no_ad", "the ad group has no ad made here to replace")
    adaptation = await adaptations.get(session, brand_id, body.adaptation_id)
    approved = adaptation.status == "approved" and await creative_qa.passed(
        session, "channel_adaptation", adaptation.id
    )
    if not approved:
        raise ProblemError(
            409, "creative_not_approved", "the creative is not approved with its QA passed"
        )
    if adaptation.id == current.adaptation_id:
        raise ProblemError(422, "creative_unchanged", "the ad shows that creative now")
    problem = await groups.creative_problem(session, adaptation)
    if problem is not None:
        raise ProblemError(409, "creative_not_usable", problem)
    return out | {
        "adaptation_id": str(adaptation.id),
        "previous_adaptation_id": str(current.adaptation_id),
        "replaces_ad_id": str(current.id),
        "replaces_ref": current.platform_ref,
        "ad_key": groups.ad_key(c, len(listed) + 1),
    }


async def _record_change(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    d: AdDecision,
    account: IntegrationAccount,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> None:
    """Store the ad group as the platform reads it after a creative swap or an audience
    change: the new ad (this decision's, showing its creative) and whom it replaced."""
    try:
        reads = await groups.read(session, ctx, c, account, limiter, credentials)
    except ProblemError:
        return  # read again with the next change or refresh
    adaptation = UUID(d.change["adaptation_id"]) if d.kind == "creative_swap" else None
    await groups.record(session, ctx, c, reads, d.id, adaptation)
    if d.kind != "creative_swap":
        return
    new = await session.scalar(
        select(Advertisement).where(Advertisement.ad_key == d.change["ad_key"])
    )
    old = await session.get(Advertisement, UUID(d.change["replaces_ad_id"]))
    if new is not None and old is not None:
        old.replaced_by_id = new.id
        await session.flush()
        await audit.record(
            session,
            ctx,
            "ads.ad.replaced",
            "advertisement",
            old.id,
            {"replaced_by": str(new.id), "ad_decision_id": str(d.id)},
        )


def check_state(c: AdCampaign, kind: str, budget_minor: int | None) -> None:
    """Whether the campaign's state allows the decision now (the paid media agent's
    proposals are checked again when it answers)."""
    _can(c, kind, budget_minor)


async def _ready(
    session: AsyncSession,
    c: AdCampaign,
    kind: str,
    budget_minor: int | None,
    adaptation_id: UUID | None = None,
    audience: "campaigns.AudienceIn | None" = None,
) -> None:
    """What every decision checks before it is asked of the gateway: the campaign's state
    allows it, no hard budget holds a resume back and nothing else is in flight."""
    _can(c, kind, budget_minor, adaptation_id, audience)
    if kind == "resume" and (held := await budget_stops.holding(session, c)) is not None:
        last = held.stop.window_end - timedelta(days=1)
        raise ProblemError(
            409,
            "budget_reached",
            f"the hard budget {held.budget.name} is spent until {campaigns.day_label(last)}:"
            " it is raised before the campaign resumes",
        )
    if await _in_flight(session, c) is not None:
        raise ProblemError(409, "decision_in_flight", "another change to it is still running")


async def _connected(session: AsyncSession, c: AdCampaign) -> IntegrationAccount:
    account = await integrations.get_account(session, c.brand_id, c.integration_account_id)
    if account.status != "connected":
        raise ProblemError(
            409,
            "integration_not_connected",
            f"the {account.display_name} account is {account.status}",
        )
    return account


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    body: DecisionChangeIn,
) -> AdDecision:
    """Decide to pause or resume a running campaign, and ask the gateway at once. 403
    ``people_only``; 409 ``version_conflict``, ``not_active``, ``not_paused``,
    ``campaign_ended``, ``not_running``, ``learning_period``, ``decision_in_flight``,
    ``integration_not_connected``, ``budget_reached`` (a resume under a hard budget its
    spend reached, 7.5.2), ``no_ad_group``, ``no_ad``, ``ads_not_built``,
    ``creative_not_approved``, ``creative_not_usable``; 422 ``unknown_kpi``,
    ``unknown_data_ref``, ``budget_unchanged``, ``creative_unchanged``,
    ``audience_unchanged``, ``audience_not_offered``. One the gateway refuses is ``rejected``."""
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person decides this for now")
    c = await campaigns.get(session, brand_id, campaign_id)
    await session.refresh(c, with_for_update=True)
    if c.version != body.version:
        raise ProblemError(
            409,
            "version_conflict",
            "the campaign changed since it was read",
            {"version": c.version},
        )
    await _ready(session, c, body.kind, body.budget_minor, body.adaptation_id, body.audience)
    campaigns.known_kpi(body.expected_outcome.kpi_key)
    await campaigns.check_refs(session, brand_id, body.data_refs)
    account = await _connected(session, c)
    change: dict[str, Any] = {}
    if body.budget_minor is not None:
        campaigns.within_limit(c, campaigns.rules_of(account), body.budget_minor)
        change = {
            "budget_kind": c.budget_kind,
            "previous_minor": c.budget_minor,
            "budget_minor": body.budget_minor,
        }
    elif body.kind in GROUP_KINDS:
        change = await _group_change(session, brand_id, c, body, campaigns.rules_of(account))
    d = AdDecision(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        ad_campaign_id=c.id,
        kind=body.kind,
        change=change,
        rationale=body.rationale,
        data_refs=body.data_refs,
        expected_outcome=body.expected_outcome.model_dump(exclude_none=True),
        status="requested",
        proposed_by_type="user",
        proposed_by_ref=str(ctx.user_id),
        requested_by=ctx.user_id,
        requested_at=datetime.now(UTC),
    )
    session.add(d)
    await session.flush()
    asked = await _ask(session, ctx, c, d, account)
    if asked.decision == "deny":
        await _stopped(session, ctx, c, d, "rejected", _refusal(asked))
    else:
        await _event(session, ctx, c, d, REQUESTED)
    await session.refresh(d)
    return d


async def _proposed(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, decision_id: UUID
) -> tuple[AdCampaign, AdDecision, UUID]:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person decides on a proposal")
    d = await get(session, brand_id, decision_id)
    await session.refresh(d, with_for_update=True)
    if d.proposed_by_type != "agent" or d.kind not in ACTIONS:
        raise ProblemError(409, "not_a_proposal", "only an agent's proposal is approved here")
    if d.status != "proposed":
        raise ProblemError(409, "already_decided", f"this proposal is already {d.status}")
    c = await campaigns.get(session, brand_id, d.ad_campaign_id)
    await session.refresh(c, with_for_update=True)
    return c, d, ctx.user_id


def _noted(d: AdDecision, who: UUID, note: str | None = None) -> None:
    # A new dict, so the JSONB column is written.
    d.agent_notes = dict(d.agent_notes or {}) | {
        "decided_by": str(who),
        "decided_at": datetime.now(UTC).isoformat(),
        "note": note,
    }


async def approve(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, decision_id: UUID, version: int
) -> AdDecision:
    """A person approves a decision the paid media agent proposed (backlog 7.4.4): it is
    asked of the Action Gateway at once as that person, exactly like their own decision, and
    the AdDecision workflow runs it. The agent stays its proposer, so whoever approves is
    never the one who made it. 403 ``people_only``; 409 ``not_a_proposal``,
    ``already_decided``, ``version_conflict`` (the campaign read), ``proposal_outdated``
    (the campaign changed since the agent proposed it: ask the agent again), and every
    refusal of a person's own decision."""
    c, d, who = await _proposed(session, ctx, brand_id, decision_id)
    if c.version != version:
        raise ProblemError(
            409,
            "version_conflict",
            "the campaign changed since it was read",
            {"version": c.version},
        )
    if (d.agent_notes or {}).get("campaign_version") != c.version:
        raise ProblemError(
            409,
            "proposal_outdated",
            "the campaign changed since this was proposed: ask the agent again",
        )
    budget = int(d.change["budget_minor"]) if d.kind == "budget_change" else None
    await _ready(session, c, d.kind, budget)
    account = await _connected(session, c)
    d.status, d.requested_by, d.requested_at = "requested", who, datetime.now(UTC)
    _noted(d, who)
    await session.flush()
    await audit.record(
        session, ctx, "ads.decision.approved", "ad_decision", d.id, {"ad_campaign_id": str(c.id)}
    )
    asked = await _ask(session, ctx, c, d, account)
    if asked.decision == "deny":
        await _stopped(session, ctx, c, d, "rejected", _refusal(asked))
    else:
        await _event(session, ctx, c, d, REQUESTED)
    await session.refresh(d)
    return d


async def reject(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, decision_id: UUID, note: str | None
) -> AdDecision:
    """A person rejects a decision the paid media agent proposed: nothing is asked and the
    campaign stays as it is. 403 ``people_only``; 409 ``not_a_proposal``,
    ``already_decided``."""
    c, d, who = await _proposed(session, ctx, brand_id, decision_id)
    kept = note.strip()[:500] if note and note.strip() else None
    _noted(d, who, kept)
    why = f"Rejected by a person: {kept}" if kept else "Rejected by a person."
    await _stopped(session, ctx, c, d, "rejected", why)
    await session.refresh(d)
    return d


async def get(session: AsyncSession, brand_id: UUID, decision_id: UUID) -> AdDecision:
    d = await session.get(AdDecision, decision_id)
    if d is None or d.brand_id != brand_id:
        raise not_found("ad decision")
    return d


# The AdDecision workflow's attempts.


async def _read(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    account: IntegrationAccount,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> AdCampaignRead | None:
    async def call(connector: Any, platform_account: Any) -> tuple[AdCampaignRead, ...]:
        return await cast("AdsConnector", connector).campaigns(platform_account)

    listed = await integrations.read(
        session, ctx, account, call, limiter=limiter, credentials=credentials
    )
    return next((r for r in listed if r.ref == c.platform_ref), None)


async def _settle_lost(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    c: AdCampaign,
    d: AdDecision,
    account: IntegrationAccount,
    lost: ActionExecution,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> DecisionAttempt | None:
    """A budget change whose answer was lost: read the campaign before anything is sent
    again, so its hold is never held twice. None: it did not change, ask again."""
    rules = campaigns.rules_of(account)
    try:
        found = await _read(session, ctx, c, account, limiter, credentials)
    except ProblemError as problem:
        if problem.status in (429, 503):
            return DecisionAttempt("requested", retry_after_seconds=launch.wait_of(problem))
        await _stopped(
            session,
            ctx,
            c,
            d,
            "failed",
            f"Its outcome is unknown and the ad account could not be read ({problem.title}): "
            "look at the campaign's budget there.",
        )
        return state_of(d)
    asked = AdBudget(cast("BudgetKind", c.budget_kind), int(d.change["budget_minor"]))
    if found is None or found.budget != asked:
        await execution.settle(
            session,
            ctx,
            store,
            lost.id,
            ExecutionResult("failed", None, b"", "not changed: the campaign has its old budget"),
            None,
        )
        return None
    raw = json.dumps(
        {"id": found.ref, "budget": {"kind": asked.kind, "amount_minor": asked.amount_minor}},
        sort_keys=True,
    ).encode()
    await execution.settle(
        session,
        ctx,
        store,
        lost.id,
        ExecutionResult("succeeded", found.ref, raw),
        Verification(True, f"{rules.name}: read back with the new budget"),
    )
    await _executed(session, ctx, c, d)
    return state_of(d)


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    decision_id: UUID,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
) -> DecisionAttempt:
    """One attempt to run a requested decision through the connector worker."""
    d = await session.get(AdDecision, decision_id, with_for_update=True)
    if d is None:
        return DecisionAttempt("missing", final=True)
    if d.status != "requested" or d.kind not in ACTIONS:
        return state_of(d)
    c = await session.get(AdCampaign, d.ad_campaign_id, with_for_update=True)
    account = await session.get(IntegrationAccount, c.integration_account_id) if c else None
    assert c is not None  # noqa: S101 (FK)
    assert account is not None  # noqa: S101 (FK)
    if account.status != "connected":
        await _stopped(
            session,
            ctx,
            c,
            d,
            "failed",
            f"The {account.display_name} account is {account.status}: reconnect it, then "
            "decide again.",
        )
        return state_of(d)
    asked = await session.get(ActionRequest, d.action_request_id)
    ran = await launch.executed_of(session, d.action_request_id)
    if d.kind == "resume" and ran is None:
        # A hard budget its spend reached after the resume was decided (7.5.2).
        held = await budget_stops.holding(session, c)
        if held is not None:
            last = held.stop.window_end - timedelta(days=1)
            await _stopped(
                session,
                ctx,
                c,
                d,
                "failed",
                f"The hard budget {held.budget.name} is spent until "
                f"{campaigns.day_label(last)}: raise it, then decide again.",
            )
            return state_of(d)
    if ran is not None and ran.status == "unknown" and d.kind == "budget_change":
        settled = await _settle_lost(session, ctx, store, c, d, account, ran, limiter, credentials)
        if settled is not None:
            return settled
    if asked is None or ran is not None:
        # Its last request ran with an unknown outcome: ask again, as the same person (the
        # worker reads the campaign before it sends anything), or as the engine that asked.
        if d.requested_by is None and d.proposed_by_ref == ad_routine.ENGINE:
            asked = await _ask_as_agent(session, ctx, c, d, account)
        else:
            assert d.requested_by is not None  # noqa: S101 (asked by a person)
            try:
                person = await iam.context_for(session, c.organization_id, d.requested_by)
            except ProblemError:
                await _stopped(
                    session,
                    ctx,
                    c,
                    d,
                    "failed",
                    "The person who decided it is no longer a member.",
                )
                return state_of(d)
            asked = await _ask(session, person, c, d, account)
    if asked.decision == "deny":
        await _stopped(session, ctx, c, d, "rejected", _refusal(asked))
        return state_of(d)
    state, approval = await launch.approval_of(session, asked)
    if state == "waiting":
        return DecisionAttempt("awaiting_approval")
    if state != "ready":
        await _stopped(session, ctx, c, d, "rejected", f"The approval was {state}.")
        return state_of(d)
    token = execution.issue(tokens.key, ctx, asked, tokens.ttl_seconds, approval)
    try:
        done = await worker.execute(
            session,
            ctx,
            store,
            tokens,
            token,
            limiter,
            account_id=account.id,
            reconcile=d.attempts > 0,
        )
    except ProblemError as problem:
        if problem.status == 429:
            return DecisionAttempt("requested", retry_after_seconds=launch.wait_of(problem))
        if problem.code == "budget_hold_expired":
            why = (
                "Its budget hold lapsed before it ran (a daily budget changes on the day it "
                "was decided): decide again."
            )
        else:
            why = f"It did not run: {problem.title}."
        await _stopped(session, ctx, c, d, "failed", why)
        return state_of(d)
    ran = done.execution
    d.attempts += 1
    rules = campaigns.rules_of(account)
    if ran.status == "succeeded" and ran.verified:
        await _executed(session, ctx, c, d)
        if d.kind in GROUP_KINDS:
            await _record_change(session, ctx, c, d, account, limiter, credentials)
        return state_of(d)
    if ran.status == "succeeded":
        detail = ran.verification_detail or "not verified"
        await _stopped(
            session, ctx, c, d, "failed", f"{rules.name} does not read it as asked ({detail})."
        )
        return state_of(d)
    if ran.status == "failed":
        error = ran.error or "refused"
        if error.startswith("rate limited") and d.attempts < MAX_ATTEMPTS:
            await session.flush()
            return DecisionAttempt("requested", retry_after_seconds=RATE_LIMIT_FLOOR)
        await _stopped(session, ctx, c, d, "failed", f"{rules.name} refused it: {error}.")
        return state_of(d)
    if d.attempts >= MAX_ATTEMPTS:
        await _stopped(
            session,
            ctx,
            c,
            d,
            "failed",
            f"No answer after {MAX_ATTEMPTS} attempts: look at the campaign in the ad account.",
        )
        return state_of(d)
    d.reason = f"Outcome unknown: {ran.error or 'no answer'}."
    await session.flush()
    return DecisionAttempt("requested", retry_after_seconds=UNKNOWN_WAIT)


async def check(session: AsyncSession, decision_id: UUID) -> DecisionAttempt:
    d = await session.get(AdDecision, decision_id)
    if d is None:
        return DecisionAttempt("missing", final=True)
    return state_of(d)
