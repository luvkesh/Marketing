"""Decisions the paid media agent proposes (backlog 7.4.4).

A person with ``ads.manage`` asks the agent to look at the brand's running campaigns (all of
them, or those chosen, at most ten). Their state is kept as the agent's input (an
``ad_review``) and the outbox event starts the ``AdReview`` workflow, which runs
``d8.media_buyer`` with its read-only tools (``mos.agent_context.ads``) and records its
answer here. Each proposal its checks let through becomes an ``ad_decision`` ``proposed``
by the agent, with its rationale, data refs and expected outcome, and notes for the person
who decides (its confidence, the checks' warnings, the campaign's version when proposed);
one they block, or one the campaign's state no longer allows, is kept in the review's
``dropped`` with why. A newer proposal for a campaign withdraws the agent's older pending
one.

Nothing runs from here: a person approves a proposal (``decisions.approve``, asked of the
Action Gateway as that person) or rejects it (``decisions.reject``). Every write is
audited.
"""

from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import campaigns, decisions, launch
from mos.ads.models import (
    MAX_REVIEW_CAMPAIGNS,
    OPEN_REVIEW,
    AdCampaign,
    AdDecision,
    AdReview,
)
from mos.agents.contracts import (
    MediaCampaign,
    MediaDecisionProposals,
    MediaReviewRequest,
    ProposedDecision,
)
from mos.agents.validation import validate
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.governance import routine
from mos.measurement import ads as ad_numbers
from mos.outbox import service as outbox
from mos.tenancy.models import Brand

AGENT: Final = "d8.media_buyer"
CONTRACT: Final = "paid_media.decision_proposals@1"
REQUESTED: Final = "ads.review_requested"
# Reviews a brand may have waiting or being analysed at once (each one costs a run).
MAX_OPEN: Final = 1
RUNNING: Final = ("active", "paused")
NOTHING_RUNNING = "The brand has no running campaign to look at."


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person asks the paid media agent")
    return ctx.user_id


def _today(c: AdCampaign) -> Any:
    return datetime.now(UTC).astimezone(ZoneInfo(c.time_zone)).date()


def _given(c: AdCampaign, now: datetime) -> MediaCampaign:
    measurable = ad_numbers.campaign_kpis()
    kpis = sorted(set(measurable) | ({c.kpi_key} if c.kpi_key in measurable else set()))
    return MediaCampaign(
        ref=f"ad_campaign:{c.id}",
        name=c.name[:200],
        channel=c.channel,
        objective=c.objective[:60],
        hypothesis=c.hypothesis[:2_000],
        status="active" if c.status == "active" else "paused",
        learning=c.learning_until is not None and c.learning_until > now,
        budget_kind="daily" if c.budget_kind == "daily" else "lifetime",
        budget_minor=c.budget_minor,
        currency=c.currency,
        first_day=c.first_day,
        last_day=c.last_day,
        today=_today(c),
        kpi_key=c.kpi_key,
        kpis=kpis,
    )


async def _running(
    session: AsyncSession, brand_id: UUID, ids: list[UUID] | None
) -> list[AdCampaign]:
    found = [
        c
        for c in await campaigns.listed(session, brand_id, limit=500)
        if c.status in RUNNING and c.last_day >= _today(c)
    ]
    if ids is None:
        return found[:MAX_REVIEW_CAMPAIGNS]
    known = {c.id: c for c in found}
    chosen = list(dict.fromkeys(ids))
    missing = [str(i) for i in chosen if i not in known]
    if missing:
        raise ProblemError(
            422, "campaign_not_running", "these campaigns are not running for the brand", missing
        )
    return [known[i] for i in chosen]


async def ask(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, campaign_ids: list[UUID] | None
) -> AdReview:
    """Records a person's request with the running campaigns as they are. 403
    ``people_only``; 409 ``too_many_requests``; 422 ``campaign_not_running``,
    ``nothing_running``, ``validation_failed`` (more than ten chosen)."""
    who = _person(ctx)
    if campaign_ids is not None and len(campaign_ids) > MAX_REVIEW_CAMPAIGNS:
        raise ProblemError(
            422, "validation_failed", f"choose at most {MAX_REVIEW_CAMPAIGNS} campaigns"
        )
    waiting = await session.scalar(
        select(func.count())
        .select_from(AdReview)
        .where(AdReview.brand_id == brand_id, AdReview.status.in_(OPEN_REVIEW))
    )
    if (waiting or 0) >= MAX_OPEN:
        raise ProblemError(
            409, "too_many_requests", "the paid media agent is already looking at this brand"
        )
    chosen = await _running(session, brand_id, campaign_ids)
    if not chosen:
        raise ProblemError(422, "nothing_running", NOTHING_RUNNING)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    now = datetime.now(UTC)
    request = MediaReviewRequest(
        brand_name=brand.name,
        campaigns=[_given(c, now) for c in chosen],
        max_change_percent=routine.BUDGET_PERCENT,
    )
    realms = {c.data_realm for c in chosen}
    row = AdReview(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        status="requested",
        requested_by=who,
        request=request.model_dump(mode="json"),
        campaigns=len(chosen),
        gaps=[],
        dropped=[],
        # A review that includes demo campaigns is demo.
        data_realm="demo" if "demo" in realms else realms.pop(),
    )
    session.add(row)
    await session.flush()
    data = {"brand_id": str(brand_id), "campaigns": len(chosen), "chosen": campaign_ids is not None}
    await audit.record(session, ctx, REQUESTED, "ad_review", row.id, data)
    await outbox.emit(session, ctx, REQUESTED, "ad_review", row.id, data, brand_id=brand_id)
    return row


async def get(session: AsyncSession, brand_id: UUID, review_id: UUID) -> AdReview:
    row = await session.get(AdReview, review_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("ad review")
    return row


async def listed(session: AsyncSession, brand_id: UUID, *, limit: int = 20) -> list[AdReview]:
    """Newest first."""
    rows = await session.scalars(
        select(AdReview)
        .where(AdReview.brand_id == brand_id)
        .order_by(AdReview.created_at.desc(), AdReview.id.desc())
        .limit(limit)
    )
    return list(rows)


async def proposals_of(session: AsyncSession, review_id: UUID) -> list[AdDecision]:
    rows = await session.scalars(
        select(AdDecision)
        .where(AdDecision.review_id == review_id)
        .order_by(AdDecision.created_at, AdDecision.id)
    )
    return list(rows)


def agent_input(row: AdReview) -> MediaReviewRequest:
    return MediaReviewRequest.model_validate(row.request)


async def _locked(session: AsyncSession, review_id: UUID) -> AdReview:
    row = await session.get(AdReview, review_id, with_for_update=True)
    if row is None:
        raise not_found("ad review")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, review_id: UUID, instance_id: UUID
) -> AdReview:
    row = await _locked(session, review_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the review is already being analysed")
    row.status = "analysing"
    row.workflow_instance_id = instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "ads.review_analysing",
        "ad_review",
        row.id,
        {"workflow_instance_id": str(instance_id)},
    )
    return row


def _now_blocks(c: AdCampaign, p: ProposedDecision) -> str | None:
    """Why the campaign's state, read now, no longer allows the proposal (the same checks
    a person's decision gets)."""
    budget = p.budget_minor if p.kind == "budget_change" else None
    try:
        decisions.check_state(c, p.kind, budget)
    except ProblemError as problem:
        return f"{problem.code}: {problem.title}"
    return None


async def _withdraw_older(
    session: AsyncSession, ctx: OrgContext, c: AdCampaign, review: AdReview
) -> None:
    older = await session.scalars(
        select(AdDecision).where(
            AdDecision.ad_campaign_id == c.id,
            AdDecision.proposed_by_type == "agent",
            AdDecision.status == "proposed",
            AdDecision.review_id != review.id,
        )
    )
    for d in older:
        d.status, d.reason = "withdrawn", "A newer proposal from the paid media agent replaced it."
        await session.flush()
        await audit.record(
            session,
            ctx,
            "ads.decision.withdrawn",
            "ad_decision",
            d.id,
            {"ad_campaign_id": str(c.id), "review_id": str(review.id)},
        )


async def record_answer(
    session: AsyncSession,
    ctx: OrgContext,
    review_id: UUID,
    execution_id: UUID,
    agent_ref: str,
    output: MediaDecisionProposals,
    now: datetime,
) -> AdReview:
    """Keeps the agent's proposals as proposed decisions, its checks run again here
    against what it was given (flags become warnings for the person who decides); a
    proposal they block, or that the campaign as it is now no longer allows, is dropped
    with why."""
    row = await _locked(session, review_id)
    if row.status not in OPEN_REVIEW:
        raise ProblemError(409, "review_closed", "the review is already answered or failed")
    request = agent_input(row)
    # What the tools showed is checked when the agent ran (its execution escalates on a
    # citation it did not read); here only what was given counts as read.
    found = validate(CONTRACT, output, request, read=_read_refs(output))
    given = {c.ref: c for c in request.campaigns}
    dropped: list[dict[str, Any]] = []
    made = 0
    for n, p in enumerate(output.proposals):
        at = f"proposals[{n}]"
        mine = [i for i in found if i.path == at or i.path.startswith(f"{at}.")]
        issues = [f"{i.code}: {i.detail}" for i in mine if i.severity == "block"]
        c: AdCampaign | None = None
        if p.campaign_ref in given:
            c = await session.get(AdCampaign, UUID(p.campaign_ref.removeprefix("ad_campaign:")))
            if c is None or c.brand_id != row.brand_id:
                c = None
                issues.append("unknown_campaign: not the brand's")
        if c is not None and not issues:
            await session.refresh(c, with_for_update=True)
            why = _now_blocks(c, p)
            if why is not None:
                issues.append(why)
            else:
                try:
                    campaigns.known_kpi(p.expected_outcome.kpi_key)
                    await campaigns.check_refs(session, row.brand_id, list(p.data_refs))
                except ProblemError as problem:
                    issues.append(f"{problem.code}: {problem.title}")
        if c is None or issues:
            dropped.append(
                {
                    "campaign_ref": p.campaign_ref,
                    "kind": p.kind,
                    "budget_minor": p.budget_minor,
                    "rationale": p.rationale,
                    "issues": issues or ["unknown_campaign: not one it was given"],
                }
            )
            continue
        await _withdraw_older(session, ctx, c, row)
        d = AdDecision(
            organization_id=row.organization_id,
            brand_id=row.brand_id,
            ad_campaign_id=c.id,
            kind=p.kind,
            change=(
                {
                    "budget_kind": c.budget_kind,
                    "previous_minor": c.budget_minor,
                    "budget_minor": p.budget_minor,
                }
                if p.kind == "budget_change"
                else {}
            ),
            rationale=p.rationale.strip(),
            data_refs=list(dict.fromkeys(p.data_refs)),
            expected_outcome=p.expected_outcome.model_dump(exclude_none=True),
            status="proposed",
            proposed_by_type="agent",
            proposed_by_ref=agent_ref,
            review_id=row.id,
            agent_notes={
                "confidence": p.confidence,
                "warnings": [f"{i.code}: {i.detail}" for i in mine if i.severity == "flag"],
                "campaign_version": c.version,
            },
        )
        session.add(d)
        await session.flush()
        await launch.event(
            session, ctx, c, "ads.decision.proposed", decision_id=str(d.id), decision_kind=d.kind
        )
        made += 1
    row.status = "answered"
    row.agent_execution_id = execution_id
    row.gaps = list(output.gaps)
    row.confidence = output.confidence
    row.dropped = dropped
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "ads.review_answered",
        "ad_review",
        row.id,
        {
            "agent_execution_id": str(execution_id),
            "proposals": made,
            "dropped": len(dropped),
            "confidence": output.confidence,
        },
    )
    return row


def _read_refs(output: MediaDecisionProposals) -> frozenset[str]:
    """The refs the proposals cite: the agent's run already refused any it did not read
    (``validation.validate(read=...)`` in the runtime), so they count as read here; their
    existence is checked against the database (``campaigns.check_refs``)."""
    return frozenset(r for p in output.proposals for r in p.data_refs)


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, review_id: UUID, reason: str, now: datetime
) -> AdReview:
    """The agent could not run or gave no usable answer: a person may ask again."""
    row = await _locked(session, review_id)
    if row.status not in OPEN_REVIEW:
        return row
    row.status, row.reason, row.finished_at = "failed", reason[:1000], now
    await session.flush()
    await audit.record(
        session, ctx, "ads.review_failed", "ad_review", row.id, {"reason": row.reason}
    )
    return row
