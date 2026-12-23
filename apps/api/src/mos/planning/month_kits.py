"""A month planned in one go: "Plan my month" (backlog 3.4.4).

A person picks one goal and a month. The ``MonthKit`` workflow (``mos.orchestration``) then
runs the agents the brand already has, one after the other, each under its own rules:

1. **Ideas**: the opportunity analyst suggests content ideas from the brand's research
   findings (``mos.opportunities.suggestions``). Skipped when the brand has no findings.
2. **Strategy**: the CMO strategist drafts a strategy for the month, kept as a version in
   review (``mos.planning.strategy``). Skipped when an approved strategy already covers the
   month, when a person is writing one, or while the strategist has no active version.
3. **Calendar**: the CMO monthly planner drafts the month's entries (``mos.planning.monthly``).
   Its plan may use the pillars of the strategy in review, and always waits for a person.

Nothing reaches the opportunities, the approved strategy or the calendar before a person
approves. One approval then does it all, in this order and in the person's name: the ideas
without issues become accepted opportunities, the strategy is approved (``strategy.approve``,
never by its author), and the plan's valid items become calendar entries, each checked again.
A step that cannot run is skipped or failed with its reason in plain words, and the rest
carries on; a kit with nothing to approve fails. Every write is audited.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import (
    PlanFinding,
    PlanObjective,
    PlanPillar,
    StrategyDraft,
    StrategyRequest,
)
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.objectives import service as objectives
from mos.objectives.models import BusinessObjective
from mos.opportunities import service as opportunities
from mos.opportunities import suggestions
from mos.opportunities.models import OpportunitySuggestion
from mos.outbox import service as outbox
from mos.planning import calendar, monthly
from mos.planning import strategy as strategies
from mos.planning.models import (
    LIVE_KIT,
    OPEN_KIT,
    WAITING_PLAN,
    MarketingStrategy,
    MonthKit,
    MonthlyPlan,
)
from mos.research.models import ResearchFinding
from mos.research.service import org_realm
from mos.tenancy.models import Brand

REQUESTED: Final = "planning.month_kit_requested"
STRATEGIST: Final = "cmo.strategist"
# Idea topics the planner is told about (each one line of its constraints).
MAX_IDEA_LINES: Final = 10
_GRADES: Final = {"A": 0, "B": 1, "C": 2, "D": 3}

NO_FINDINGS: Final = (
    "There is no research yet to base ideas on, so this step was skipped. Add research "
    "findings and the next month plan will include ideas."
)
IDEAS_BUSY: Final = (
    "Two idea requests are already being worked on, so this step was skipped. Their ideas "
    "are on the Ideas page."
)
STRATEGY_COVERS: Final = (
    "An approved strategy already covers this month, so the calendar uses its themes."
)
STRATEGY_BEING_WRITTEN: Final = (
    "A strategy for this month is already being written or reviewed, so a new one was not drafted."
)
NO_STRATEGIST: Final = (
    "The AI strategy writer is not switched on yet (it needs a passing quality check), so "
    "no strategy was drafted."
)
NOTHING_DRAFTED: Final = "Nothing could be drafted for this month. Please try again."


def _person(ctx: OrgContext) -> UUID:
    who = ctx.user_id or ctx.actor_id
    if ctx.actor_type != "user" or who is None:
        raise ProblemError(403, "person_required", "a person asks for and decides on month plans")
    return who


def _step(status: str, note: str | None = None) -> dict[str, Any]:
    return {"status": status, "note": note[:500] if note else None}


def _with_step(kit: MonthKit, step: str, status: str, note: str | None = None) -> None:
    # A new dict, so the JSONB column is written.
    kit.steps = {**kit.steps, step: _step(status, note)}


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    month: date,
    objective_id: UUID,
    entries_wanted: int,
    now: datetime | None = None,
) -> MonthKit:
    """A person asks for a month around one goal. Makes the kit, its monthly plan request and,
    when the brand has research findings, its idea request, all in the person's name; the
    outbox event starts the ``MonthKit`` workflow. One kit at a time is drafted or waits per
    brand and month (409 ``kit_in_progress``)."""
    who = _person(ctx)
    objective = await session.get(BusinessObjective, objective_id)
    if objective is None or objective.brand_id != brand_id:
        raise ProblemError(422, "objective_not_found", "unknown goal for this business")
    if objective.status != "active":
        raise ProblemError(422, "objective_not_active", "choose an active goal")
    month = monthly.first_of(month)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    this_month = monthly.first_of(
        (now or datetime.now(UTC)).astimezone(calendar.zone(brand)).date()
    )
    if month < this_month:
        raise ProblemError(422, "month_passed", "plan this month or a later one")
    if month > objective.timeframe_end or monthly.last_of(month) < objective.timeframe_start:
        raise ProblemError(
            422,
            "month_outside_goal",
            f"{monthly.month_label(month)} is outside the goal's dates "
            f"({_day(objective.timeframe_start)} to {_day(objective.timeframe_end)}): choose "
            "a month the goal runs in",
            {
                "timeframe_start": objective.timeframe_start.isoformat(),
                "timeframe_end": objective.timeframe_end.isoformat(),
            },
        )
    busy = await session.scalar(
        select(MonthKit.id).where(
            MonthKit.brand_id == brand_id, MonthKit.month == month, MonthKit.status.in_(LIVE_KIT)
        )
    )
    if busy is not None:
        raise ProblemError(
            409,
            "kit_in_progress",
            "a plan for this month is already being drafted or waits for your approval",
            {"kit_id": str(busy)},
        )
    kit = MonthKit(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        month=month,
        objective_id=objective_id,
        entries_wanted=entries_wanted,
        status="requested",
        requested_by=who,
        steps={
            "ideas": _step("waiting"),
            "strategy": _step("waiting"),
            "calendar": _step("waiting"),
        },
        data_realm=await org_realm(session, ctx),
    )
    session.add(kit)
    await session.flush()
    await monthly.request_plan(
        session,
        ctx,
        brand_id,
        month=month,
        entries_wanted=entries_wanted,
        constraints=[_goal_line(objective)],
        now=now,
        month_kit_id=kit.id,
    )
    try:
        focus = f"Ideas for {monthly.month_label(month)} that serve the goal: {objective.name}"
        asked = await suggestions.ask(session, ctx, brand_id, focus=focus[:500], emit=False)
        kit.suggestion_id = asked.id
    except ProblemError as problem:
        if problem.code not in ("no_findings", "too_many_requests"):
            raise
        _with_step(
            kit, "ideas", "skipped", NO_FINDINGS if problem.code == "no_findings" else IDEAS_BUSY
        )
    await session.flush()
    data = {"brand_id": str(brand_id), "month": month.isoformat()}
    await audit.record(
        session,
        ctx,
        "month_kit.requested",
        "month_kit",
        kit.id,
        data
        | {
            "objective_id": str(objective_id),
            "entries_wanted": entries_wanted,
            "ideas": kit.suggestion_id is not None,
        },
    )
    await outbox.emit(session, ctx, REQUESTED, "month_kit", kit.id, data, brand_id=brand_id)
    return kit


def _day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def _goal_line(objective: BusinessObjective) -> str:
    return f"Lead with this goal: {objective.name}"[:300]


async def get(session: AsyncSession, brand_id: UUID, kit_id: UUID) -> MonthKit:
    kit = await session.get(MonthKit, kit_id)
    if kit is None or kit.brand_id != brand_id:
        raise not_found("month plan")
    return kit


async def plan_of(session: AsyncSession, kit: MonthKit) -> MonthlyPlan | None:
    found: MonthlyPlan | None = await session.scalar(
        select(MonthlyPlan).where(MonthlyPlan.month_kit_id == kit.id)
    )
    return found


@dataclass(frozen=True)
class View:
    """A kit with its parts, for people to read."""

    kit: MonthKit
    objective: BusinessObjective | None
    suggestion: OpportunitySuggestion | None
    strategy: MarketingStrategy | None
    plan: MonthlyPlan | None
    # Theme key to name, from the kit's own strategy and every approved (or since replaced)
    # strategy over the month, so a plan that uses an approved strategy's themes reads well.
    pillar_names: dict[str, str] = field(default_factory=dict)
    # The steps as they stand now: a strategy decided on the Strategy page says so.
    steps: dict[str, Any] = field(default_factory=dict)


async def _pillar_names(
    session: AsyncSession, kit: MonthKit, own: MarketingStrategy | None
) -> dict[str, str]:
    rows = list(
        await session.scalars(
            select(MarketingStrategy)
            .where(
                MarketingStrategy.brand_id == kit.brand_id,
                MarketingStrategy.status.in_(("approved", "superseded")),
                MarketingStrategy.period_start <= monthly.last_of(kit.month),
                MarketingStrategy.period_end >= kit.month,
            )
            # Older first, the approved last, so the names in force win.
            .order_by(
                MarketingStrategy.status.desc(),
                MarketingStrategy.version,
                MarketingStrategy.id,
            )
        )
    )
    names: dict[str, str] = {}
    for strategy in [*rows, *([own] if own is not None else [])]:
        for p in strategy.pillars:
            if p.get("key") and p.get("name"):
                names[str(p["key"])] = str(p["name"])
    return names


ELSEWHERE: Final = {
    "approved": "Approved on the Strategy page",
    "superseded": "Replaced by a newer approved strategy",
    "draft": "Sent back to draft on the Strategy page",
}


def live_steps(kit: MonthKit, strategy: MarketingStrategy | None) -> dict[str, Any]:
    """The kit's steps, with the strategy step saying what happened to its strategy when it
    was decided outside the month plan (on the Strategy page)."""
    steps = dict(kit.steps)
    step = steps.get("strategy")
    if strategy is None or step is None or step["status"] != "done":
        return steps
    approved_here = bool(kit.outcome and kit.outcome.get("strategy_approved"))
    if strategy.status in ELSEWHERE and not approved_here and kit.status in ("ready", "applied"):
        steps["strategy"] = _step("done", ELSEWHERE[strategy.status])
    return steps


async def view(session: AsyncSession, kit: MonthKit) -> View:
    # Writes of this transaction first, so the timestamps the database sets are loaded.
    await session.flush()
    await session.refresh(kit)
    strategy = (
        None if kit.strategy_id is None else await session.get(MarketingStrategy, kit.strategy_id)
    )
    return View(
        kit=kit,
        objective=await session.get(BusinessObjective, kit.objective_id),
        suggestion=(
            None
            if kit.suggestion_id is None
            else await session.get(OpportunitySuggestion, kit.suggestion_id)
        ),
        strategy=strategy,
        plan=await plan_of(session, kit),
        pillar_names=await _pillar_names(session, kit, strategy),
        steps=live_steps(kit, strategy),
    )


async def listed(
    session: AsyncSession, brand_id: UUID, *, month: date | None = None, limit: int = 30
) -> list[View]:
    """Newest first."""
    query = (
        select(MonthKit)
        .where(MonthKit.brand_id == brand_id)
        .order_by(MonthKit.created_at.desc(), MonthKit.id.desc())
        .limit(limit)
    )
    if month is not None:
        query = query.where(MonthKit.month == monthly.first_of(month))
    return [await view(session, kit) for kit in await session.scalars(query)]


# --- the workflow's steps ------------------------------------------------------------------


async def _locked(session: AsyncSession, kit_id: UUID) -> MonthKit:
    kit = await session.get(MonthKit, kit_id, with_for_update=True)
    if kit is None:
        raise not_found("month plan")
    return kit


async def start(
    session: AsyncSession, ctx: OrgContext, kit_id: UUID, workflow_instance_id: UUID
) -> MonthKit:
    kit = await _locked(session, kit_id)
    if kit.status == "requested":
        kit.status = "working"
        kit.workflow_instance_id = workflow_instance_id
        if kit.suggestion_id is not None:
            _with_step(kit, "ideas", "running")
        await session.flush()
        await audit.record(
            session,
            ctx,
            "month_kit.working",
            "month_kit",
            kit.id,
            {"brand_id": str(kit.brand_id), "workflow_instance_id": str(workflow_instance_id)},
        )
    return kit


def pending_ideas(suggestion: OpportunitySuggestion | None) -> list[tuple[int, dict[str, Any]]]:
    """The candidates one approval would accept: still pending, without issues or warnings
    (a candidate repeating an open topic is left for the Ideas page)."""
    if suggestion is None or suggestion.status != "answered":
        return []
    return [
        (i, c)
        for i, c in enumerate(suggestion.candidates)
        if c["status"] == "pending" and not c.get("issues") and not c.get("warnings")
    ]


async def ideas_finished(session: AsyncSession, ctx: OrgContext, kit_id: UUID) -> MonthKit:
    """Keeps how the ideas step went, from the idea request the analyst answered (or not)."""
    kit = await _locked(session, kit_id)
    if kit.status not in OPEN_KIT or kit.suggestion_id is None:
        return kit
    if kit.steps["ideas"]["status"] != "running":
        return kit
    suggestion = await session.get(OpportunitySuggestion, kit.suggestion_id)
    if suggestion is not None and suggestion.status == "answered":
        count = len(pending_ideas(suggestion))
        note = (
            f"{count} idea{'' if count == 1 else 's'} to approve"
            if count
            else ("The AI found no new idea it could support with your research.")
        )
        _with_step(kit, "ideas", "done", note)
    else:
        why = (suggestion.reason if suggestion is not None else None) or "No ideas came back."
        _with_step(kit, "ideas", "failed", why)
    await session.flush()
    return kit


async def strategy_skip_reason(session: AsyncSession, kit: MonthKit) -> str | None:
    """Why no strategy is drafted for the kit's month, or None when one should be."""
    start, end = kit.month, monthly.last_of(kit.month)
    if await strategies.covering(session, kit.brand_id, start) and await strategies.covering(
        session, kit.brand_id, end
    ):
        return STRATEGY_COVERS
    existing = await strategies.open_version(session, kit.brand_id, start, end)
    if existing is not None and not (
        existing.status == "draft" and existing.created_by_type == "agent"
    ):
        return STRATEGY_BEING_WRITTEN
    return None


async def skip_strategy(session: AsyncSession, kit_id: UUID, status: str, note: str) -> MonthKit:
    kit = await _locked(session, kit_id)
    if kit.status in OPEN_KIT and kit.strategy_id is None:
        _with_step(kit, "strategy", status, note)
        await session.flush()
    return kit


async def strategy_running(session: AsyncSession, kit_id: UUID) -> MonthKit:
    kit = await _locked(session, kit_id)
    if kit.status in OPEN_KIT and kit.strategy_id is None:
        _with_step(kit, "strategy", "running")
        await session.flush()
    return kit


async def strategist_input(session: AsyncSession, kit: MonthKit) -> StrategyRequest:
    """What the strategist may draft with: the brand's active objectives and weights, the
    chosen goal, active findings of the kit's data realm, the topics of the kit's ideas, and
    the pillars of the strategy approved last."""
    brand = await session.get(Brand, kit.brand_id)
    if brand is None:
        raise not_found("brand")
    active = list(
        await session.scalars(
            select(BusinessObjective)
            .where(BusinessObjective.brand_id == kit.brand_id, BusinessObjective.status == "active")
            .order_by(BusinessObjective.priority, BusinessObjective.name, BusinessObjective.id)
            .limit(20)
        )
    )
    if not active:
        raise ProblemError(422, "no_active_objectives", "the strategy needs an active goal")
    weights = {
        item["objective_id"]: str(item["display_percent"])
        for item in (await objectives.current_weights(session, kit.brand_id)).items
    }
    targets = await objectives.targets_for(session, [o.id for o in active])
    findings = list(
        await session.scalars(
            select(ResearchFinding)
            .where(
                ResearchFinding.brand_id == kit.brand_id,
                ResearchFinding.data_realm == kit.data_realm,
                ResearchFinding.status == "active",
            )
            .order_by(ResearchFinding.relevance.desc(), ResearchFinding.id)
            .limit(60)
        )
    )
    findings.sort(key=lambda f: (_GRADES.get(f.evidence_grade, 9), -f.relevance))
    suggestion = (
        None
        if kit.suggestion_id is None
        else await session.get(OpportunitySuggestion, kit.suggestion_id)
    )
    latest = await session.scalar(
        select(MarketingStrategy)
        .where(MarketingStrategy.brand_id == kit.brand_id, MarketingStrategy.status == "approved")
        .order_by(MarketingStrategy.period_end.desc(), MarketingStrategy.approved_at.desc())
        .limit(1)
    )
    return StrategyRequest(
        brand_name=brand.name,
        period_start=kit.month,
        period_end=monthly.last_of(kit.month),
        goal_id=kit.objective_id if any(o.id == kit.objective_id for o in active) else None,
        objectives=[
            PlanObjective(
                id=o.id,
                name=o.name,
                weight=weights.get(o.id),
                kpi_keys=sorted({t.kpi_key for t in targets[o.id]})[:20],
            )
            for o in active
        ],
        findings=[
            PlanFinding(topic=f.topic, summary=f.summary[:1000], evidence_grade=f.evidence_grade)
            for f in findings[:30]
        ],
        idea_topics=[c["topic"][:300] for _, c in pending_ideas(suggestion)][:30],
        current_pillars=[
            PlanPillar(key=p["key"], name=p["name"], mix_target_pct=p.get("mix_target_pct"))
            for p in (latest.pillars if latest is not None else [])
        ][:8],
    )


async def record_strategy(
    session: AsyncSession,
    kit_id: UUID,
    execution_id: UUID,
    draft: StrategyDraft,
    now: datetime,
) -> MonthKit:
    """Keeps the strategist's draft as a strategy version in review, written by its run. A
    draft the strategy rules refuse fails the step with the reason; the kit carries on."""
    kit = await _locked(session, kit_id)
    if kit.status not in OPEN_KIT or kit.strategy_id is not None:
        return kit
    run = OrgContext(org_id=kit.organization_id, actor_type="agent", actor_id=execution_id)
    try:
        strategy = await strategies.submit_agent_draft(
            session,
            run,
            kit.brand_id,
            period_start=kit.month,
            period_end=monthly.last_of(kit.month),
            title=draft.title,
            summary=draft.summary,
            pillars=[
                strategies.Pillar(p.key, p.name, p.description, p.mix_target_pct)
                for p in draft.pillars
            ],
            objective_ids=draft.objective_ids,
            now=now,
        )
    except ProblemError as problem:
        _with_step(kit, "strategy", "failed", f"The draft could not be kept: {problem.title}.")
        await session.flush()
        return kit
    kit.strategy_id = strategy.id
    _with_step(kit, "strategy", "done", f"{len(draft.pillars)} themes to approve")
    await session.flush()
    return kit


async def brief_planner(session: AsyncSession, kit_id: UUID) -> MonthlyPlan | None:
    """Before the calendar step: tells the planner (through the plan's constraints) the goal
    to lead with and the idea topics waiting for the same approval. Returns the plan to
    draft, or None when it is no longer waiting to be drafted."""
    kit = await _locked(session, kit_id)
    plan = await plan_of(session, kit)
    if kit.status not in OPEN_KIT or plan is None or plan.status != "requested":
        return None
    suggestion = (
        None
        if kit.suggestion_id is None
        else await session.get(OpportunitySuggestion, kit.suggestion_id)
    )
    objective = await session.get(BusinessObjective, kit.objective_id)
    lines = [] if objective is None else [_goal_line(objective)]
    for _, candidate in pending_ideas(suggestion)[:MAX_IDEA_LINES]:
        lines.append(f"Build on this idea if it fits: {candidate['topic']}"[:300])
    plan.constraints = lines
    _with_step(kit, "calendar", "running")
    await session.flush()
    return plan


async def finish(session: AsyncSession, ctx: OrgContext, kit_id: UUID) -> MonthKit:
    """After the calendar step: the kit is ready when something waits for the person, and
    failed (with the reason) when nothing does."""
    kit = await _locked(session, kit_id)
    if kit.status not in OPEN_KIT:
        return kit
    parts = await view(session, kit)
    plan = parts.plan
    usable = 0
    if plan is not None and plan.status in WAITING_PLAN:
        usable = len(monthly.valid(plan.items))
    if plan is not None and usable:
        note = f"{usable} calendar entr{'y' if usable == 1 else 'ies'} to approve"
        if usable < len(plan.items):
            note += f"; {len(plan.items) - usable} left out because they break a calendar rule"
        _with_step(kit, "calendar", "done", note)
    else:
        why = (plan.reason if plan is not None else None) or "The calendar could not be drafted."
        _with_step(kit, "calendar", "failed", why)
    waiting_plan = usable > 0
    in_review = parts.strategy is not None and parts.strategy.status == "in_review"
    if waiting_plan or in_review or pending_ideas(parts.suggestion):
        kit.status = "ready"
    else:
        kit.status = "failed"
        kit.reason = kit.steps["calendar"]["note"] or NOTHING_DRAFTED
        if plan is not None:
            # Nothing in it can be added: it no longer waits for a person.
            await monthly.fail_with_kit(session, ctx, plan, kit.reason)
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"month_kit.{kit.status}",
        "month_kit",
        kit.id,
        {
            "brand_id": str(kit.brand_id),
            "steps": {k: v["status"] for k, v in kit.steps.items()},
            "reason": kit.reason,
        },
    )
    return kit


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, kit_id: UUID, reason: str
) -> MonthKit:
    """The workflow itself failed: the kit stops, so a person can ask again. A plan still
    waiting to be drafted fails with it (it would block the month otherwise)."""
    kit = await _locked(session, kit_id)
    if kit.status not in OPEN_KIT:
        return kit
    plan = await plan_of(session, kit)
    if plan is not None and plan.status in ("requested", "drafting"):
        await monthly.mark_failed(session, ctx, plan.id, reason)
    kit.status = "failed"
    kit.reason = reason[:1000]
    await session.flush()
    await audit.record(
        session,
        ctx,
        "month_kit.failed",
        "month_kit",
        kit.id,
        {"brand_id": str(kit.brand_id), "reason": kit.reason},
    )
    return kit


# --- the person's decision -----------------------------------------------------------------


async def _ready(session: AsyncSession, ctx: OrgContext, brand_id: UUID, kit_id: UUID) -> MonthKit:
    _person(ctx)
    kit = await session.get(MonthKit, kit_id, with_for_update=True)
    if kit is None or kit.brand_id != brand_id:
        raise not_found("month plan")
    if kit.status != "ready":
        raise ProblemError(409, f"kit_{kit.status}", f"this month plan is {kit.status}")
    return kit


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _decided_notes(kit: MonthKit, status: str, outcome: dict[str, Any]) -> None:
    """Once decided, a drafted step says what the decision did with it, not what was left to
    approve ("8 calendar entries to approve" would be wrong after the approval)."""
    done = {step for step, value in kit.steps.items() if value["status"] == "done"}
    if status == "applied":
        notes = {
            "ideas": f"{_plural(outcome['ideas_accepted'], 'idea', 'ideas')} accepted",
            "strategy": "Approved" if outcome["strategy_approved"] else "Not changed",
            "calendar": (
                f"{_plural(outcome['entries_created'], 'post', 'posts')} added to the calendar"
            ),
        }
    else:
        notes = {
            "ideas": "Rejected with the month plan",
            "strategy": "Sent back to draft with the month plan",
            "calendar": "Rejected: nothing was added to the calendar",
        }
    for step in done:
        _with_step(kit, step, "done", notes[step])


async def _decided(
    session: AsyncSession,
    ctx: OrgContext,
    kit: MonthKit,
    status: str,
    note: str | None,
    outcome: dict[str, Any],
    now: datetime,
) -> MonthKit:
    kit.status = status
    _decided_notes(kit, status, outcome)
    kit.decided_by = _person(ctx)
    kit.decided_at = now
    kit.note = note.strip()[:1000] if note and note.strip() else None
    kit.outcome = outcome
    await session.flush()
    await audit.record(
        session,
        ctx,
        "month_kit.approved" if status == "applied" else "month_kit.rejected",
        "month_kit",
        kit.id,
        {"brand_id": str(kit.brand_id), **outcome},
    )
    return kit


async def approve(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    kit_id: UUID,
    *,
    note: str | None = None,
    now: datetime | None = None,
) -> MonthKit:
    """One approval, in the person's name, in one transaction: the ideas without issues
    become accepted opportunities, the strategy in review is approved, and the plan's valid
    items become calendar entries (each checked again, now that the strategy is approved).
    Approving a kit with a strategy needs ``strategy.approve`` as well."""
    moment = now or datetime.now(UTC)
    kit = await _ready(session, ctx, brand_id, kit_id)
    parts = await view(session, kit)
    in_review = parts.strategy is not None and parts.strategy.status == "in_review"
    if in_review and "strategy.approve" not in ctx.permissions:
        raise ProblemError(
            403,
            "forbidden",
            "approving this month plan also approves a strategy: needs strategy.approve",
        )

    accepted = 0
    if parts.suggestion is not None:
        for index, _ in pending_ideas(parts.suggestion):
            _, opportunity = await suggestions.accept(
                session, ctx, brand_id, parts.suggestion.id, index, moment
            )
            await opportunities.set_status(
                session, ctx, brand_id, opportunity.id, status="accepted", reason=None, now=moment
            )
            accepted += 1

    if in_review and parts.strategy is not None:
        await strategies.move(
            session,
            ctx,
            brand_id,
            parts.strategy.id,
            target="approved",
            note="Approved with the month plan",
            now=moment,
        )

    created = 0
    if parts.plan is not None and parts.plan.status in WAITING_PLAN:
        try:
            plan = await monthly.approve(
                session, ctx, brand_id, parts.plan.id, note=note, with_kit=True
            )
            created = sum(1 for item in plan.items if item.get("entry_id"))
        except ProblemError as problem:
            if problem.code != "nothing_to_apply":
                raise
            # Every item broke a rule by now: the plan is closed with the kit.
            await monthly.reject(
                session,
                ctx,
                brand_id,
                parts.plan.id,
                note="No item met the calendar's rules when the month plan was approved.",
                with_kit=True,
            )
    outcome = {
        "ideas_accepted": accepted,
        "strategy_approved": in_review,
        "entries_created": created,
    }
    return await _decided(session, ctx, kit, "applied", note, outcome, moment)


async def reject(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    kit_id: UUID,
    *,
    note: str | None = None,
    now: datetime | None = None,
) -> MonthKit:
    """Turns the whole kit down: its pending ideas are rejected, the strategy goes back to
    draft with the note, and the plan is rejected. Nothing reaches the calendar."""
    moment = now or datetime.now(UTC)
    kit = await _ready(session, ctx, brand_id, kit_id)
    parts = await view(session, kit)
    why = note.strip()[:500] if note and note.strip() else "Rejected with the month plan"
    if parts.suggestion is not None and parts.suggestion.status == "answered":
        for index, candidate in enumerate(parts.suggestion.candidates):
            if candidate["status"] == "pending":
                await suggestions.reject(
                    session, ctx, brand_id, parts.suggestion.id, index, why, moment
                )
    if parts.strategy is not None and parts.strategy.status == "in_review":
        await strategies.move(
            session, ctx, brand_id, parts.strategy.id, target="draft", note=why, now=moment
        )
    if parts.plan is not None and parts.plan.status in WAITING_PLAN:
        await monthly.reject(session, ctx, brand_id, parts.plan.id, note=note, with_kit=True)
    outcome = {"ideas_accepted": 0, "strategy_approved": False, "entries_created": 0}
    return await _decided(session, ctx, kit, "rejected", note, outcome, moment)
