"""Launching paid campaigns (backlog 7.4.2).

A person with ``ads.manage`` launches a draft whose policy checks all pass. The Action
Gateway decides then (``ads.create_campaign``, department ``paid_media``, as that person),
holding the most the campaign can cost by the platform's rules in every budget around it
(``payload.spend``, ``mos.connectors.ads.exposure``). The AdCampaign workflow then makes
it through the connector worker: the platform's campaign is made paused, with its own cap
no higher than what was held, read back, and only then turned on; the worker reads it again
to verify it. Only a campaign read back active and as asked is ``active``.

A lost answer is found before any retry: the engine reads the ad account for the
campaign's tag and settles the unknown outcome from what it reads (``execution.settle``).
Found, the campaign is launched on that outcome and its hold kept. Not found, the hold is
freed and the next attempt is a new gateway request asked as the same person (the worker
reads once more before it makes anything). A hold that lapsed before it ran is asked for
again.

What stops a launch before the platform made anything puts the campaign back to draft with
the reason: the gateway refused it, an approver rejected it or let it expire, the platform
refused it, the account or its requester is gone. That launch decision keeps its outcome
(rejected or failed) and a new one with the same rationale is proposed, so the person can
fix the draft and launch again. A campaign is ``failed`` only when the platform may have
it: made but not read as asked, or no answer after five attempts. Look for it in the ad
account then.

After the launch the platform learns for ``Ads.learning_days`` days from its first day:
until ``learning_until`` nothing but a pause or a resume changes it (``changeable``, 409
``learning_period``).
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, Final, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import campaigns, groups
from mos.ads.models import MAX_LAUNCH_ATTEMPTS, AdCampaign, AdDecision
from mos.audit import service as audit
from mos.connectors import ads as ad_rules
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import (
    AdBudget,
    AdCampaignRead,
    AdGroupRead,
    Ads,
    AdsConnector,
    BudgetKind,
    ExecutionResult,
    Verification,
)
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox
from mos.plans import features

ACTION: Final = ad_rules.CREATE
DEPARTMENT: Final = "paid_media"
REQUESTED: Final = "ads.campaign.launch_requested"
RATE_LIMIT_FLOOR: Final = 30.0
UNKNOWN_WAIT: Final = 30.0
# What changes a campaign while the platform learns.
LEARNING_OK: Final = frozenset({"pause", "resume"})


class LaunchIn(BaseModel):
    version: int = Field(ge=1, description="The version read: a changed draft is not launched.")


@dataclass(frozen=True)
class LaunchAttempt:
    # The campaign's status, or its launch state while it is launching.
    status: str
    retry_after_seconds: float | None = None
    final: bool = False


def state_of(c: AdCampaign) -> LaunchAttempt:
    if c.status == "launching":
        return LaunchAttempt(c.launch_state or "queued")
    return LaunchAttempt(c.status, final=True)


def attempt_key(c: AdCampaign) -> str:
    """The idempotency key of the launch's newest gateway request."""
    return f"ad-campaign:{c.id}:{c.launch_requests}"


def _budget(c: AdCampaign) -> AdBudget:
    return AdBudget(cast("BudgetKind", c.budget_kind), c.budget_minor)


def payload_of(c: AdCampaign, rules: Ads, parts: dict[str, Any] | None = None) -> dict[str, Any]:
    """``ads.create_campaign`` in the product's own shape (``mos.connectors.ads``), with the
    ad group and ad of ``groups.plan`` when given."""
    budget = _budget(c)
    return (parts or {}) | {
        "campaign_key": c.campaign_key,
        "name": c.name,
        "objective": c.objective,
        "budget": {"kind": budget.kind, "amount_minor": budget.amount_minor},
        "first_day": c.first_day.isoformat(),
        "last_day": c.last_day.isoformat(),
        "time_zone": c.time_zone,
        "spend": ad_rules.exposure(rules, budget, c.first_day, c.last_day, c.time_zone, c.currency),
        "activate": True,
    }


def target_of(c: AdCampaign, account: IntegrationAccount) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ad_campaign_id": str(c.id),
        "integration_account_id": str(account.id),
        "platform": account.platform,
    }
    if c.campaign_id is not None:
        # Pauses and budgets of the planning campaign bind it.
        out["campaign_id"] = str(c.campaign_id)
    return out


def changeable(c: AdCampaign, kind: str, now: datetime | None = None) -> None:
    """While the platform learns, only turning a campaign off and on again changes it (409
    ``learning_period``): no budget, creative or audience change."""
    now = now or datetime.now(UTC)
    if kind not in LEARNING_OK and c.learning_until is not None and now < c.learning_until:
        raise ProblemError(
            409,
            "learning_period",
            f"the platform learns until {c.learning_until.isoformat()}: only a pause or a resume "
            "until then",
            {"learning_until": c.learning_until.isoformat()},
        )


async def event(
    session: AsyncSession, ctx: OrgContext, c: AdCampaign, kind: str, **data: object
) -> None:
    body: dict[str, Any] = {
        "status": c.status,
        "launch_state": c.launch_state,
        "integration_account_id": str(c.integration_account_id),
        "platform_ref": c.platform_ref,
        "reason": c.reason,
        "version": c.version,
        **data,
    }
    await audit.record(session, ctx, kind, "ad_campaign", c.id, body)
    await outbox.emit(session, ctx, kind, "ad_campaign", c.id, body, brand_id=c.brand_id)


async def _launch_decision(session: AsyncSession, c: AdCampaign) -> AdDecision | None:
    """The launch decision in play: the newest that is proposed, requested or executed."""
    found: AdDecision | None = await session.scalar(
        select(AdDecision)
        .where(
            AdDecision.ad_campaign_id == c.id,
            AdDecision.kind == "launch",
            AdDecision.status.in_(("proposed", "requested", "executed")),
        )
        .order_by(AdDecision.created_at.desc(), AdDecision.id.desc())
        .limit(1)
        .with_for_update()
    )
    return found


async def _ask(
    session: AsyncSession,
    person: OrgContext,
    c: AdCampaign,
    decision: AdDecision,
    account: IntegrationAccount,
    rules: Ads,
    run: int | None,
) -> ActionRequest:
    """A new gateway request for the launch, asked as the person who launched it. ``run``
    is the launch it belongs to (the AdCampaign workflow's, ``launch`` in its target), so
    a decided approval wakes that workflow at once; None when it is not known."""
    c.launch_requests += 1
    parts = await groups.plan(session, c, rules)
    target = target_of(c, account) | ({"launch": run} if run is not None else {})
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=c.brand_id,
            action_type=ACTION,
            department=DEPARTMENT,
            idempotency_key=attempt_key(c),
            payload=payload_of(c, rules, parts),
            channel=c.channel,
            target_ref=target,
        ),
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
    )
    decision.action_request_id = submitted.request.id
    await session.flush()
    return submitted.request


def run_of(asked: ActionRequest | None) -> int | None:
    """The launch an earlier request of it belonged to (``launch`` in its target)."""
    found = (asked.target_ref or {}).get("launch") if asked is not None else None
    return found if isinstance(found, int) and not isinstance(found, bool) else None


def _refusal(asked: ActionRequest) -> str:
    reasons = "; ".join(str(r.get("message")) for r in asked.reasons)
    return f"Your controls stopped it: {reasons}"


async def _back_to_draft(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    decision: AdDecision,
    outcome: str,
    reason: str,
) -> None:
    """Nothing was made: the campaign is a draft again and its launch is proposed anew."""
    decision.status, decision.reason = outcome, reason[:1000]
    again = AdDecision(
        organization_id=c.organization_id,
        brand_id=c.brand_id,
        ad_campaign_id=c.id,
        kind="launch",
        change={},
        rationale=decision.rationale,
        data_refs=list(decision.data_refs),
        expected_outcome=dict(decision.expected_outcome),
        status="proposed",
        proposed_by_type=decision.proposed_by_type,
        proposed_by_ref=decision.proposed_by_ref,
    )
    session.add(again)
    c.status, c.launch_state, c.reason = "draft", None, reason[:1000]
    c.version += 1
    await session.flush()
    await event(
        session,
        ctx,
        c,
        "ads.campaign.launch_stopped",
        decision_id=str(decision.id),
        outcome=outcome,
        proposed_again=str(again.id),
    )


async def _failed(
    session: AsyncSession, ctx: OrgContext, c: AdCampaign, decision: AdDecision, reason: str
) -> None:
    """The platform may have it: a person looks in the ad account."""
    decision.status = "failed"
    c.status, c.launch_state, c.reason = "failed", None, reason[:1000]
    c.version += 1
    await session.flush()
    await event(session, ctx, c, "ads.campaign.failed", decision_id=str(decision.id))


async def _launched(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    decision: AdDecision,
    rules: Ads,
    ref: str,
    verified: bool,
    detail: str,
) -> None:
    now = datetime.now(UTC)
    zone = ZoneInfo(c.time_zone)
    starts = max(now, datetime.combine(c.first_day, time(0), zone))
    ends = datetime.combine(c.last_day + timedelta(days=1), time(0), zone)
    c.platform_ref = ref
    c.launch_state = None
    c.launched_at = now
    # The platform settles in for its first days, never past the campaign's last day.
    c.learning_until = max(now, min(starts + timedelta(days=rules.learning_days), ends))
    c.version += 1
    if not verified:
        await _failed(
            session,
            ctx,
            c,
            decision,
            f"{rules.name} made it, but it does not read as asked ({detail}): check it in the "
            "ad account, it may be spending.",
        )
        return
    c.status, c.reason = "active", None
    decision.status, decision.executed_at = "executed", now
    within = int(decision.expected_outcome.get("within_days", 0))
    decision.evaluate_after = max(c.first_day, now.astimezone(zone).date()) + timedelta(days=within)
    await session.flush()
    await event(
        session,
        ctx,
        c,
        "ads.campaign.launched",
        decision_id=str(decision.id),
        learning_until=c.learning_until.isoformat(),
    )


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    body: LaunchIn,
) -> AdCampaign:
    """Ask to launch a draft. 403 ``people_only``; 409 ``not_a_draft``, ``version_conflict``,
    ``integration_not_connected``, ``checks_failed`` (naming them). A launch the gateway
    refuses leaves a draft with the reason."""
    await features.require(session, ctx.org_id, "ads")
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person launches a paid campaign")
    c = await campaigns.locked_draft(session, brand_id, campaign_id, body.version)
    account = await integrations.get_account(session, brand_id, c.integration_account_id)
    if account.status != "connected":
        raise ProblemError(
            409,
            "integration_not_connected",
            f"the {account.display_name} account is {account.status}",
        )
    rules = campaigns.rules_of(account)
    now = datetime.now(UTC)
    checks = await campaigns.run_checks(session, ctx, c, account, now)
    failing = [x.stored() for x in checks if not x.passed]
    if failing:
        raise ProblemError(
            409,
            "checks_failed",
            "; ".join(x["message"] for x in failing),
            {"checks": failing},
        )
    c.checks, c.checked_at = [x.stored() for x in checks], now
    decision = await _launch_decision(session, c)
    if decision is None or decision.status != "proposed":
        raise ProblemError(409, "no_launch_decision", "the draft has no proposed launch")
    decision.status = "requested"
    c.status, c.launch_state, c.reason = "launching", "queued", None
    c.launch_requested_by, c.launch_requested_at = ctx.user_id, now
    c.version += 1
    await session.flush()
    asked = await _ask(session, ctx, c, decision, account, rules, c.launch_requests + 1)
    if asked.decision == "deny":
        await _back_to_draft(session, ctx, c, decision, "rejected", _refusal(asked))
        await session.refresh(c)
        return c
    if asked.decision == "needs_approval":
        c.launch_state = "awaiting_approval"
    await session.flush()
    await event(
        session,
        ctx,
        c,
        REQUESTED,
        decision_id=str(decision.id),
        action_request_id=str(asked.id),
        most_minor=campaigns.most_minor(c, rules),
        launch=c.launch_requests,
    )
    await session.refresh(c)
    return c


# The AdCampaign workflow's attempts.


async def _set(
    session: AsyncSession, ctx: OrgContext, c: AdCampaign, state: str, reason: str | None
) -> None:
    c.launch_state, c.reason = state, reason[:1000] if reason else None
    await session.flush()
    await event(session, ctx, c, f"ads.campaign.{state}")


async def approval_of(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    """ready (with the approval, if one was needed), waiting, or the approval's status."""
    if asked.decision == "allow":
        return "ready", None
    if asked.decision != "needs_approval":
        return "refused", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


def wait_of(problem: ProblemError) -> float:
    detail = problem.detail if isinstance(problem.detail, dict) else {}
    return max(float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR)), 1.0)


async def executed_of(session: AsyncSession, request_id: UUID | None) -> ActionExecution | None:
    if request_id is None:
        return None
    found: ActionExecution | None = await session.scalar(
        select(ActionExecution).where(ActionExecution.action_request_id == request_id)
    )
    return found


async def _read_back(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    account: IntegrationAccount,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> AdCampaignRead | None:
    """The platform's campaign with this campaign's tag, if it has one."""

    async def call(connector: Any, platform_account: Any) -> tuple[AdCampaignRead, ...]:
        return await cast("AdsConnector", connector).campaigns(platform_account)

    listed = await integrations.read(
        session, ctx, account, call, limiter=limiter, credentials=credentials
    )
    tag = ad_rules.tag(c.campaign_key)
    return next((r for r in listed if r.tag == tag and r.status != "removed"), None)


def _as_asked(c: AdCampaign, read: AdCampaignRead) -> bool:
    return read.status == "active" and read.budget == _budget(c)


def groups_as_asked(payload: dict[str, Any], reads: tuple[AdGroupRead, ...]) -> bool:
    """The launch's ad group and ad read back active, the group with its audience."""
    group, ad = ad_rules.read_groups(payload)
    if group is None:
        return True
    found = next((g for g in reads if g.tag == ad_rules.tag(group.key)), None)
    if found is None or found.status != "active":
        return False
    if ad_rules.read_audience(found.audience) != group.audience:
        return False
    if ad is None:
        return True
    kind = ad.creative.destination.kind
    return any(
        x.tag == ad_rules.tag(ad.key)
        and x.status == "active"
        and x.destination == kind
        and (x.form_ref is not None) == (kind == ad_rules.FORM)
        for x in found.ads
    )


async def _record_groups(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    decision: AdDecision,
    account: IntegrationAccount,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> None:
    """Store the launched campaign's ad groups and ads as the platform reads them. A read
    that fails leaves them for the next read (``groups.refresh``)."""
    if c.status != "active":
        return
    try:
        reads = await groups.read(session, ctx, c, account, limiter, credentials)
    except ProblemError:
        return
    await groups.record(session, ctx, c, reads, decision.id)


async def _settle_lost(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    c: AdCampaign,
    decision: AdDecision,
    account: IntegrationAccount,
    rules: Ads,
    lost: ActionExecution,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> LaunchAttempt | None:
    """Read the ad account before anything is sent again. None: not made, ask again."""
    try:
        found = await _read_back(session, ctx, c, account, limiter, credentials)
    except ProblemError as problem:
        if problem.status in (429, 503):
            return LaunchAttempt("unknown", retry_after_seconds=wait_of(problem))
        await _failed(
            session,
            ctx,
            c,
            decision,
            f"Its outcome is unknown and the ad account could not be read ({problem.title}): "
            "look for it there.",
        )
        return state_of(c)
    if found is None:
        await execution.settle(
            session,
            ctx,
            store,
            lost.id,
            ExecutionResult(
                "failed", None, b"", "not made: no campaign in the ad account has its tag"
            ),
            None,
        )
        return None
    verified = _as_asked(c, found)
    asked = await session.get(ActionRequest, lost.action_request_id)
    if verified and asked is not None and asked.payload.get("ad_group") is not None:
        c.platform_ref = found.ref
        try:
            reads = await groups.read(session, ctx, c, account, limiter, credentials)
        except ProblemError as problem:
            if problem.status in (429, 503):
                return LaunchAttempt("unknown", retry_after_seconds=wait_of(problem))
            raise
        verified = groups_as_asked(dict(asked.payload), reads)
    detail = "read back active as asked" if verified else "it does not read as asked"
    raw = json.dumps({"id": found.ref, "status": found.status}, sort_keys=True).encode()
    await execution.settle(
        session,
        ctx,
        store,
        lost.id,
        ExecutionResult("succeeded", found.ref, raw),
        Verification(verified, f"{rules.name}: {detail}"),
    )
    await _launched(session, ctx, c, decision, rules, found.ref, verified, detail)
    return state_of(c)


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    campaign_id: UUID,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
    *,
    steps: bool = False,
) -> LaunchAttempt:
    """One attempt to launch a launching campaign through the connector worker. With
    ``steps`` (a ``stepped_session``, as the worker runs it) the launch is committed as
    begun before the ad platform is called: a worker that dies mid-call leaves it unknown,
    and the next attempt reads the ad account for it by its tag before launching again
    (t5-02)."""
    c = await session.get(AdCampaign, campaign_id, with_for_update=True)
    if c is None:
        return LaunchAttempt("missing", final=True)
    if c.status != "launching":
        return state_of(c)
    decision = await _launch_decision(session, c)
    if decision is None or decision.status != "requested":
        return LaunchAttempt(c.launch_state or "queued", final=True)
    account = await session.get(IntegrationAccount, c.integration_account_id)
    assert account is not None  # noqa: S101 (FK)
    rules = campaigns.rules_of(account)
    previous = await executed_of(session, decision.action_request_id)
    if previous is not None and previous.status == "executing":
        # An earlier attempt began this launch and stopped before it recorded the answer.
        begun = await session.get(ActionRequest, previous.action_request_id)
        assert begun is not None  # noqa: S101 (FK)
        try:
            previous = await worker.stopped_send(session, ctx, store, begun) or previous
        except ProblemError as problem:
            return LaunchAttempt(c.launch_state or "queued", retry_after_seconds=wait_of(problem))
    lost = previous is not None and previous.status == "unknown"
    if account.status != "connected":
        if lost:
            await _failed(
                session,
                ctx,
                c,
                decision,
                f"Its outcome is unknown and the {account.display_name} account is "
                f"{account.status}: reconnect it and look for the campaign in the ad account.",
            )
        else:
            await _back_to_draft(
                session,
                ctx,
                c,
                decision,
                "failed",
                f"The {account.display_name} account is {account.status}: reconnect it, then "
                "launch again.",
            )
        return state_of(c)
    if previous is not None and lost:
        settled = await _settle_lost(
            session, ctx, store, c, decision, account, rules, previous, limiter, credentials
        )
        if settled is not None:
            await _record_groups(session, ctx, c, decision, account, limiter, credentials)
            return settled
        previous = await executed_of(session, decision.action_request_id)
    asked = await session.get(ActionRequest, decision.action_request_id)
    if asked is None or previous is not None:
        # Executed already (its outcome is known now): the next attempt is a new request.
        assert c.launch_requested_by is not None  # noqa: S101 (launching_state)
        try:
            person = await iam.context_for(session, c.organization_id, c.launch_requested_by)
        except ProblemError:
            await _back_to_draft(
                session,
                ctx,
                c,
                decision,
                "failed",
                "The person who asked to launch it is no longer a member: launch it again.",
            )
            return state_of(c)
        asked = await _ask(session, person, c, decision, account, rules, run_of(asked))
    if asked.decision == "deny":
        await _back_to_draft(session, ctx, c, decision, "rejected", _refusal(asked))
        return state_of(c)
    state, approval = await approval_of(session, asked)
    if state == "waiting":
        if c.launch_state != "awaiting_approval":
            await _set(session, ctx, c, "awaiting_approval", None)
        return LaunchAttempt("awaiting_approval")
    if state != "ready":
        await _back_to_draft(session, ctx, c, decision, "rejected", f"The approval was {state}.")
        return state_of(c)
    if c.launch_state == "awaiting_approval":
        await _set(session, ctx, c, "queued", None)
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
            reconcile=c.launch_attempts > 0,
            steps=steps,
        )
    except ProblemError as problem:
        if problem.status == 429:
            return LaunchAttempt(c.launch_state or "queued", retry_after_seconds=wait_of(problem))
        if problem.code == "budget_hold_expired":
            # Nothing ran: the hold lapsed while it waited. Hold it again on a new request.
            assert c.launch_requested_by is not None  # noqa: S101 (launching_state)
            person = await iam.context_for(session, c.organization_id, c.launch_requested_by)
            await _ask(session, person, c, decision, account, rules, run_of(asked))
            return LaunchAttempt(c.launch_state or "queued", retry_after_seconds=1.0)
        await _back_to_draft(
            session, ctx, c, decision, "failed", f"It did not run: {problem.title}."
        )
        return state_of(c)
    executed = done.execution
    c.launch_attempts += 1
    if executed.status == "succeeded" and executed.platform_ref:
        await _launched(
            session,
            ctx,
            c,
            decision,
            rules,
            executed.platform_ref,
            bool(executed.verified),
            executed.verification_detail or "not verified",
        )
        await _record_groups(session, ctx, c, decision, account, limiter, credentials)
        return state_of(c)
    if executed.status == "failed":
        error = executed.error or f"{rules.name} refused it"
        if error.startswith("rate limited") and c.launch_attempts < MAX_LAUNCH_ATTEMPTS:
            await session.flush()
            return LaunchAttempt(c.launch_state or "queued", retry_after_seconds=RATE_LIMIT_FLOOR)
        if error == "credential expired":
            error = f"the {account.display_name} sign-in expired: reconnect it"
        await _back_to_draft(
            session, ctx, c, decision, "failed", f"{rules.name} refused it: {error}."
        )
        return state_of(c)
    reason = f"Outcome unknown: {executed.error or 'no answer'}."
    if c.launch_attempts >= MAX_LAUNCH_ATTEMPTS:
        await _failed(
            session,
            ctx,
            c,
            decision,
            f"{reason} Stopped after {MAX_LAUNCH_ATTEMPTS} attempts: look for it in the ad "
            "account.",
        )
        return state_of(c)
    await _set(session, ctx, c, "unknown", reason)
    return LaunchAttempt("unknown", retry_after_seconds=UNKNOWN_WAIT)


async def gave_up(session: AsyncSession, ctx: OrgContext, campaign_id: UUID) -> LaunchAttempt:
    """Its workflow stopped trying after a long outage (t5-01): a launch that may have
    reached the ad account fails for a person to look there; one that never went is a
    draft again, to launch when ready. Never left "launching"."""
    c = await session.get(AdCampaign, campaign_id, with_for_update=True)
    if c is None:
        return LaunchAttempt("missing", final=True)
    if c.status != "launching":
        return state_of(c)
    decision = await _launch_decision(session, c)
    if decision is None or decision.status != "requested":
        return state_of(c)
    if await worker.may_have_gone(session, decision.action_request_id):
        await _failed(session, ctx, c, decision, worker.GAVE_UP_UNKNOWN)
    else:
        await _back_to_draft(session, ctx, c, decision, "failed", worker.GAVE_UP)
    return state_of(c)


async def end_past(
    session: AsyncSession,
    ctx: OrgContext,
    integration_account_id: UUID,
    now: datetime | None = None,
) -> int:
    """Mark the account's running campaigns whose last day has passed (in the account's
    time zone) ended: no decision changes them any more. One with a change still in flight
    is left for the next time. Audited, with ``ads.campaign.ended`` on the event stream.
    How many it ended."""
    now = now or datetime.now(UTC)
    rows = await session.scalars(
        select(AdCampaign)
        .where(
            AdCampaign.integration_account_id == integration_account_id,
            AdCampaign.status.in_(campaigns.RUNNING),
            # A day's slack for the account's time zone; ``over`` decides.
            AdCampaign.last_day < now.date() + timedelta(days=1),
        )
        .order_by(AdCampaign.created_at, AdCampaign.id)
        .with_for_update(skip_locked=True)
    )
    ended = 0
    for c in rows:
        if not campaigns.over(c, now):
            continue
        busy = await session.scalar(
            select(AdDecision.id).where(
                AdDecision.ad_campaign_id == c.id,
                AdDecision.kind != "launch",
                AdDecision.status == "requested",
            )
        )
        if busy is not None:
            continue
        was = c.status
        c.status = "ended"
        c.reason = campaigns.ended_reason(c)
        c.version += 1
        await session.flush()
        await event(session, ctx, c, "ads.campaign.ended", was=was)
        ended += 1
    return ended


async def check(session: AsyncSession, campaign_id: UUID) -> LaunchAttempt:
    c = await session.get(AdCampaign, campaign_id)
    if c is None:
        return LaunchAttempt("missing", final=True)
    return state_of(c)
