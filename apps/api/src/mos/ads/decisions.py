"""Changes to a running paid campaign as decisions (backlog 7.4.3, part 1: pause and resume).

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
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import campaigns, launch
from mos.ads.models import AdCampaign, AdDecision
from mos.audit import service as audit
from mos.connectors import ads as ad_rules
from mos.connectors.ratelimit import RateLimiter
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.storage import ObjectStore
from mos.governance import execution
from mos.governance import service as gateway
from mos.governance.models import ActionRequest
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox

ACTIONS: Final = {"pause": ad_rules.PAUSE, "resume": ad_rules.RESUME}
REQUESTED: Final = "ads.decision.requested"
MAX_ATTEMPTS: Final = 5
RATE_LIMIT_FLOOR: Final = 30.0
UNKNOWN_WAIT: Final = 30.0


class DecisionChangeIn(campaigns.DecisionIn):
    kind: Literal["pause", "resume"]
    version: int = Field(ge=1, description="The campaign's version read.")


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


def _today(c: AdCampaign) -> Any:
    return datetime.now(UTC).astimezone(ZoneInfo(c.time_zone)).date()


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
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=c.brand_id,
            action_type=ACTIONS[d.kind],
            department=launch.DEPARTMENT,
            idempotency_key=attempt_key(d),
            payload={"campaign_ref": c.platform_ref},
            channel=c.channel,
            target_ref=target,
        ),
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
    )
    d.action_request_id = submitted.request.id
    await session.flush()
    return submitted.request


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
    if d.kind == "pause":
        c.status, c.reason = "paused", f"Paused: {d.rationale}"[:1000]
    else:
        c.status, c.reason = "active", None
    c.version += 1
    await session.flush()
    await _event(session, ctx, c, d, "ads.decision.executed")
    await launch.event(
        session,
        ctx,
        c,
        "ads.campaign.paused" if d.kind == "pause" else "ads.campaign.resumed",
        decision_id=str(d.id),
    )


def _refusal(asked: ActionRequest) -> str:
    reasons = "; ".join(str(r.get("message")) for r in asked.reasons)
    return f"The Action Gateway refused it: {reasons}"


async def _in_flight(session: AsyncSession, c: AdCampaign) -> AdDecision | None:
    found: AdDecision | None = await session.scalar(
        select(AdDecision).where(
            AdDecision.ad_campaign_id == c.id,
            AdDecision.kind != "launch",
            AdDecision.status == "requested",
        )
    )
    return found


def _can(c: AdCampaign, kind: str) -> None:
    if kind == "pause" and c.status != "active":
        raise ProblemError(
            409, "not_active", f"only an active campaign is paused; it is {c.status}"
        )
    if kind == "resume":
        if c.status != "paused":
            raise ProblemError(
                409, "not_paused", f"only a paused campaign is resumed; it is {c.status}"
            )
        if c.last_day < _today(c):
            raise ProblemError(409, "campaign_ended", "the campaign's last day has passed")
    launch.changeable(c, kind)


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    body: DecisionChangeIn,
) -> AdDecision:
    """Decide to pause or resume a running campaign, and ask the gateway at once. 403
    ``people_only``; 409 ``version_conflict``, ``not_active``, ``not_paused``,
    ``campaign_ended``, ``decision_in_flight``, ``integration_not_connected``; 422
    ``unknown_kpi``, ``unknown_data_ref``. One the gateway refuses is ``rejected``."""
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
    _can(c, body.kind)
    if await _in_flight(session, c) is not None:
        raise ProblemError(409, "decision_in_flight", "another change to it is still running")
    campaigns.known_kpi(body.expected_outcome.kpi_key)
    await campaigns.check_refs(session, brand_id, body.data_refs)
    account = await integrations.get_account(session, brand_id, c.integration_account_id)
    if account.status != "connected":
        raise ProblemError(
            409,
            "integration_not_connected",
            f"the {account.display_name} account is {account.status}",
        )
    d = AdDecision(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        ad_campaign_id=c.id,
        kind=body.kind,
        change={},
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


async def get(session: AsyncSession, brand_id: UUID, decision_id: UUID) -> AdDecision:
    d = await session.get(AdDecision, decision_id)
    if d is None or d.brand_id != brand_id:
        raise not_found("ad decision")
    return d


# The AdDecision workflow's attempts.


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    decision_id: UUID,
    limiter: RateLimiter | None = None,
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
    if asked is None or ran is not None:
        # Its last request ran with an unknown outcome: ask again, as the same person (the
        # worker reads the campaign before it sends anything).
        assert d.requested_by is not None  # noqa: S101 (asked by a person)
        try:
            person = await iam.context_for(session, c.organization_id, d.requested_by)
        except ProblemError:
            await _stopped(
                session, ctx, c, d, "failed", "The person who decided it is no longer a member."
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
        await _stopped(session, ctx, c, d, "failed", f"It did not run: {problem.title}.")
        return state_of(d)
    ran = done.execution
    d.attempts += 1
    rules = campaigns.rules_of(account)
    if ran.status == "succeeded" and ran.verified:
        await _executed(session, ctx, c, d)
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
