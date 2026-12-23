"""Pausing the platform's campaigns with an emergency pause (backlog 7.8.1).

A pause stops every action in its scope at the Action Gateway and again at the connector
worker's check before it runs. A pause that also pauses the platform's campaigns
(``pause_switch.pause_platform``) goes further: the CampaignPause workflow asks for an
``ads.pause`` for every active paid campaign in its scope, asked by the pause itself
(requester type ``pause``). A safety action is never refused by a pause, so these run
while everything else is stopped. Each campaign is asked once per pause (idempotency key
``ads-pause:<pause>:<campaign>:<n>``; a later attempt only after an unknown answer or a
rate limit, and the worker then reads the campaign first), and the worker verifies it by
reading it back paused. A paused campaign keeps the reason; releasing the pause resumes
nothing on its own (a resume is a decision, 7.4.3).

In scope: the organization, the brand, the ``paid_media`` department, the campaign's
channel or its planning campaign, as ``mos.governance.service.covering_pause`` reads them.

A hard budget its spend reached pauses the campaigns under it the same way
(``mos.ads.budget_stops``, 7.5.2): ``stop`` takes who asks (an ``Asker``) and the campaigns.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import AdCampaign
from mos.audit import service as audit
from mos.budget.models import Budget
from mos.connectors import ads as ad_rules
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import ExecutionResult
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.governance import execution
from mos.governance import service as gateway
from mos.governance.gateway import Requester
from mos.governance.models import ActionExecution, ActionRequest, PauseSwitch
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox

ACTION: Final = ad_rules.PAUSE
DEPARTMENT: Final = "paid_media"
MAX_ATTEMPTS: Final = 5
# Campaigns asked per round; the workflow comes back at once for the rest.
PER_ROUND: Final = 25
RETRY_SECONDS: Final = 30.0


@dataclass(frozen=True)
class Asker:
    """Who asks for the pauses, and what each campaign and event is told."""

    requester: Requester
    # Idempotency keys are ``<prefix>:<campaign>:<n>``.
    prefix: str
    # Added to each request's target_ref and to each event.
    target: dict[str, str]
    scope: str
    paused_reason: str
    # How a refusal reads on the campaign, before why.
    failed_prefix: str


def of_switch(switch: PauseSwitch) -> Asker:
    return Asker(
        requester=Requester("pause", str(switch.id)),
        prefix=f"ads-pause:{switch.id}",
        target={"pause_id": str(switch.id)},
        scope=switch.scope_type,
        paused_reason=f"Paused with the {switch.scope_type} pause: {switch.reason}",
        failed_prefix=f"The {switch.scope_type} pause could not pause it: ",
    )


@dataclass(frozen=True)
class PauseRound:
    # Paused in this round; failed (they stay active) and still to do, in scope now.
    paused: int
    failed: int
    pending: int
    retry_after_seconds: float | None = None

    @property
    def final(self) -> bool:
        return self.pending == 0


def covers(switch: PauseSwitch, c: AdCampaign) -> bool:
    """Whether the pause's scope holds the campaign."""
    same_brand = switch.brand_id is None or switch.brand_id == c.brand_id
    match switch.scope_type:
        case "org":
            return True
        case "brand":
            return switch.brand_id == c.brand_id
        case "department":
            return switch.scope_key == DEPARTMENT and same_brand
        case "channel":
            return switch.scope_key == c.channel and same_brand
        case "campaign":
            return (
                c.campaign_id is not None
                and switch.brand_id == c.brand_id
                and switch.scope_key == str(c.campaign_id)
            )
    return False


def key_prefix(switch: PauseSwitch, c: AdCampaign) -> str:
    return f"{of_switch(switch).prefix}:{c.id}"


async def _asked(
    session: AsyncSession, asker: Asker, c: AdCampaign
) -> list[tuple[ActionRequest, ActionExecution | None]]:
    """This asker's requests for the campaign, oldest first, with their executions."""
    rows = await session.execute(
        select(ActionRequest, ActionExecution)
        .outerjoin(ActionExecution, ActionExecution.action_request_id == ActionRequest.id)
        .where(ActionRequest.idempotency_key.startswith(f"{asker.prefix}:{c.id}:"))
        .order_by(ActionRequest.created_at, ActionRequest.id)
    )
    return [(r, e) for r, e in rows]


async def _event(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    asker: Asker,
    kind: str,
    **data: object,
) -> None:
    body: dict[str, Any] = {
        "status": c.status,
        "platform_ref": c.platform_ref,
        **asker.target,
        "scope": asker.scope,
        "reason": c.reason,
        **data,
    }
    await audit.record(session, ctx, kind, "ad_campaign", c.id, body)
    await outbox.emit(session, ctx, kind, "ad_campaign", c.id, body, brand_id=c.brand_id)


async def _paused(session: AsyncSession, ctx: OrgContext, c: AdCampaign, asker: Asker) -> None:
    c.status = "paused"
    c.reason = asker.paused_reason[:1000]
    c.version += 1
    await session.flush()
    await _event(session, ctx, c, asker, "ads.campaign.paused")


async def _failed(
    session: AsyncSession, ctx: OrgContext, c: AdCampaign, asker: Asker, why: str
) -> str:
    c.reason = f"{asker.failed_prefix}{why}"[:1000]
    await session.flush()
    await _event(session, ctx, c, asker, "ads.campaign.pause_failed")
    return "failed"


async def _not_run(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    token: str,
    c: AdCampaign,
    asker: Asker,
    why: str,
) -> str:
    """The worker refused to run it (its ad account is no longer connected, say): recorded
    as failed against the request, so a later round reads the outcome and says it once."""
    try:
        redeemed = await execution.redeem(session, ctx, tokens.key, token)
    except ProblemError:
        pass  # no longer redeemable: a later round asks again
    else:
        result = ExecutionResult("failed", None, why.encode(), error=why)
        await execution.record(session, ctx, store, redeemed, result, None)
    return await _failed(session, ctx, c, asker, why)


def _rate_limited(ran: ActionExecution) -> bool:
    return (ran.error or "").startswith("rate limited")


def _settled(asked: list[tuple[ActionRequest, ActionExecution | None]]) -> str | None:
    """What this pause already settled for the campaign: paused, failed, or None."""
    if not asked:
        return None
    request, ran = asked[-1]
    if request.decision == "deny":
        return "failed"
    if ran is None:
        return None
    if ran.status == "succeeded":
        return "paused" if ran.verified else "failed"
    last_try = len(asked) >= MAX_ATTEMPTS
    if ran.status == "failed" and (not _rate_limited(ran) or last_try):
        return "failed"
    if ran.status == "unknown" and last_try:
        return "failed"
    return None


async def _one(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    asker: Asker,
    c: AdCampaign,
    limiter: RateLimiter | None,
) -> tuple[str, float | None]:
    """paused, failed, or pending (with how long to wait). Each outcome is recorded once:
    a later round reads it from this asker's requests."""
    asked = await _asked(session, asker, c)
    settled = _settled(asked)
    if settled is not None:
        return settled, None
    account = await session.get(IntegrationAccount, c.integration_account_id)
    assert account is not None  # noqa: S101 (FK)
    if asked and asked[-1][1] is None:
        request = asked[-1][0]  # asked, not run yet
    else:
        target: dict[str, Any] = {
            "ad_campaign_id": str(c.id),
            "integration_account_id": str(account.id),
            "platform": account.platform,
            **asker.target,
        }
        submitted = await gateway.submit(
            session,
            ctx,
            gateway.ActionRequestIn(
                brand_id=c.brand_id,
                action_type=ACTION,
                department=DEPARTMENT,
                idempotency_key=f"{asker.prefix}:{c.id}:{len(asked) + 1}",
                payload={"campaign_ref": c.platform_ref},
                channel=c.channel,
                target_ref=target,
            ),
            asker.requester,
            integrations=integrations.AccountIntegrations(),
        )
        request = submitted.request
        asked.append((request, None))
    if request.decision != "allow":
        reasons = "; ".join(str(r.get("message")) for r in request.reasons)
        why = f"your controls stopped it: {reasons}"
        return await _failed(session, ctx, c, asker, why), None
    token = execution.issue(tokens.key, ctx, request, tokens.ttl_seconds, None)
    try:
        done = await worker.execute(
            session,
            ctx,
            store,
            tokens,
            token,
            limiter,
            account_id=account.id,
            reconcile=len(asked) > 1,
        )
    except ProblemError as problem:
        if problem.status == 429:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            return "pending", max(float(detail.get("retry_after_seconds", RETRY_SECONDS)), 1.0)
        return await _not_run(session, ctx, store, tokens, token, c, asker, problem.title), None
    ran = done.execution
    asked[-1] = (request, ran)
    if ran.status == "succeeded" and ran.verified:
        await _paused(session, ctx, c, asker)
        return "paused", None
    if _settled(asked) is None:
        return "pending", RETRY_SECONDS
    if ran.status == "succeeded":
        why = ran.verification_detail or "it does not read back paused"
    elif ran.status == "unknown":
        why = f"no answer after {MAX_ATTEMPTS} attempts; pause it in the ad account"
    else:
        why = ran.error or "refused"
    return await _failed(session, ctx, c, asker, why), None


async def stop(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    asker: Asker,
    campaigns: list[AdCampaign],
    limiter: RateLimiter | None = None,
) -> PauseRound:
    """One round: ask to pause each of ``campaigns`` (active, locked by the caller) not
    settled yet, at most ``PER_ROUND`` of them."""
    paused = failed = pending = worked = 0
    waits: list[float] = []
    for c in campaigns:
        settled = _settled(await _asked(session, asker, c))
        if settled is None and worked >= PER_ROUND:
            pending += 1  # the next round, at once
            waits.append(1.0)
            continue
        if settled is None:
            worked += 1
            outcome, wait = await _one(session, ctx, store, tokens, asker, c, limiter)
        else:
            outcome, wait = settled, None
        if outcome == "paused":
            paused += 1
        elif outcome == "failed":
            failed += 1
        else:
            pending += 1
            waits.append(wait or RETRY_SECONDS)
    return PauseRound(paused, failed, pending, min(waits) if waits else None)


async def run(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    pause_id: UUID,
    limiter: RateLimiter | None = None,
) -> PauseRound:
    """One round: ask to pause each active campaign in the pause's scope not done yet."""
    switch = await session.get(PauseSwitch, pause_id)
    if switch is None or not switch.pause_platform or switch.released_at is not None:
        return PauseRound(0, 0, 0)
    rows = list(
        await session.scalars(
            select(AdCampaign)
            .where(AdCampaign.status == "active", AdCampaign.platform_ref.is_not(None))
            .order_by(AdCampaign.created_at, AdCampaign.id)
            .with_for_update(skip_locked=True)
        )
    )
    in_scope = [c for c in rows if covers(switch, c)]
    return await stop(session, ctx, store, tokens, of_switch(switch), in_scope, limiter)


# What a campaign's own history shows of the pauses asked for it by a pause or a hard
# budget (7.8.1, 7.5.2): no person decided them, so they are not ``ad_decision`` rows.


@dataclass(frozen=True)
class AutomaticPause:
    requested_at: datetime
    by: Literal["budget", "pause"]
    # The hard budget's name, or the pause's scope and reason.
    name: str
    status: Literal["requested", "executed", "failed"]
    finished_at: datetime | None
    reason: str | None


async def automatic(session: AsyncSession, c: AdCampaign) -> list[AutomaticPause]:
    """The pauses a pause or a hard budget asked for the campaign, oldest first: one per
    pause or budget stop, as its newest request stands."""
    rows = await session.execute(
        select(ActionRequest, ActionExecution)
        .outerjoin(ActionExecution, ActionExecution.action_request_id == ActionRequest.id)
        .where(
            ActionRequest.brand_id == c.brand_id,
            ActionRequest.action_type == ACTION,
            ActionRequest.requester_type.in_(("budget", "pause")),
            ActionRequest.target_ref["ad_campaign_id"].astext == str(c.id),
        )
        .order_by(ActionRequest.created_at, ActionRequest.id)
    )
    asks: dict[str, list[tuple[ActionRequest, ActionExecution | None]]] = {}
    for r, e in rows:
        # Keys are ``<prefix>:<campaign>:<n>``: one asker per prefix.
        asks.setdefault(r.idempotency_key.rsplit(":", 2)[0], []).append((r, e))
    out: list[AutomaticPause] = []
    for asked in asks.values():
        first, (last, ran) = asked[0][0], asked[-1]
        settled = _settled(asked)
        status: Literal["requested", "executed", "failed"] = (
            "executed" if settled == "paused" else "failed" if settled == "failed" else "requested"
        )
        why: str | None = None
        if status == "failed":
            if last.decision == "deny":
                why = "; ".join(str(x.get("message")) for x in last.reasons) or None
            elif ran is not None:
                why = ran.error or ran.verification_detail
        if last.requester_type == "budget":
            budget = await session.get(Budget, UUID(last.requester_ref))
            name, by = (budget.name if budget else "a hard budget"), "budget"
        else:
            switch = await session.get(PauseSwitch, UUID(last.requester_ref))
            name = f"the {switch.scope_type} pause: {switch.reason}" if switch else "a pause"
            by = "pause"
        out.append(
            AutomaticPause(
                requested_at=first.created_at,
                by=cast("Literal['budget', 'pause']", by),
                name=name,
                status=status,
                finished_at=ran.finished_at if ran is not None else None,
                reason=why,
            )
        )
    return out
