"""Monthly plans (backlog 3.4.3; PRD PLN-01, PLN-02; AUTONOMY_POLICY.md §3).

A person asks for a month's plan. The ``MonthlyPlan`` workflow (``mos.orchestration``) then:

1. gives the CMO monthly planner what it may plan with (``planner_input``): the brand's
   active objectives and their weights, registry KPIs, channels and formats, pillars of the
   approved strategy, open campaigns, accepted opportunities, active research findings of
   the plan's data realm, and the topics already planned that month;
2. checks every item in code (``check_items``) against the calendar's rules, the month, and
   the clock; when some items break them, asks the planner once more with the reasons, and
   escalates the plan to a person (``escalate``) when they still do;
3. has the Brand Guardian review the plan, then asks the Action Gateway
   (``decide``, ``calendar.plan_month``, never routine): allowed at L5 with a passing
   review, the entries are created as the planner's run; otherwise the plan waits for a
   person (``proposed``), or is refused with the gateway's reasons.

A person who can edit the calendar approves a waiting plan (its valid items become entries
in their name, each checked again) or rejects it. Each entry made from a plan names it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import (
    BrandReview,
    MonthlyPlanRequest,
    PlanCampaign,
    PlanChannel,
    PlanFinding,
    PlanKpi,
    PlannedItem,
    PlanObjective,
    PlanOpportunity,
    PlanPillar,
)
from mos.agents.contracts import MonthlyPlan as PlanOutput
from mos.agents.models import AgentExecution
from mos.agents.registry import Registry
from mos.agents.registry import registry as agent_registry
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.governance import service as governance
from mos.governance.gateway import Requester
from mos.governance.models import ActionRequest
from mos.integrations.models import IntegrationAccount
from mos.measurement.registry import registry as kpi_registry
from mos.objectives import service as objectives
from mos.objectives.models import BusinessObjective
from mos.opportunities.models import ContentOpportunity
from mos.outbox import service as outbox
from mos.planning import calendar
from mos.planning import strategy as strategies
from mos.planning.models import (
    LIVE_KIT,
    OPEN_PLAN,
    WAITING_PLAN,
    CalendarEntry,
    Campaign,
    MarketingStrategy,
    MonthKit,
    MonthlyPlan,
)
from mos.research.models import ResearchFinding
from mos.research.service import org_realm
from mos.tenancy.models import Brand

ACTION_TYPE = "calendar.plan_month"
# How far ahead a month may be planned: a typo such as December 9999 is refused.
MONTHS_AHEAD = 24


def _months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month


PLANNER = "cmo.monthly_planner"
REQUESTED = "planning.monthly_plan_requested"
MAX_ATTEMPTS = 2
MAX_CONSTRAINTS = 30
KIT_WAITS = "Part of a one-click month plan: one approval covers its ideas, strategy and calendar."
_GRADES = {"A": 0, "B": 1, "C": 2, "D": 3}


def first_of(day: date) -> date:
    return day.replace(day=1)


def last_of(month: date) -> date:
    following = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    return following - timedelta(days=1)


def month_label(month: date) -> str:
    return month.strftime("%B %Y")


def day_label(day: date) -> str:
    """1 Jan 2027: the way people read a day (not 2027-01-01)."""
    return f"{day.day} {day:%b %Y}"


def _person(ctx: OrgContext) -> UUID:
    who = ctx.user_id or ctx.actor_id
    if ctx.actor_type != "user" or who is None:
        raise ProblemError(403, "person_required", "a person asks for and decides on plans")
    return who


async def _brand(session: AsyncSession, brand_id: UUID) -> Brand:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand


async def _active_objectives(session: AsyncSession, brand_id: UUID) -> list[BusinessObjective]:
    rows = await session.scalars(
        select(BusinessObjective)
        .where(BusinessObjective.brand_id == brand_id, BusinessObjective.status == "active")
        .order_by(BusinessObjective.priority, BusinessObjective.name, BusinessObjective.id)
    )
    return list(rows)


async def request_plan(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    month: date,
    entries_wanted: int,
    constraints: Sequence[str] = (),
    now: datetime | None = None,
    month_kit_id: UUID | None = None,
) -> MonthlyPlan:
    """A person asks the planner for a month (any day of it). The workflow starts from the
    outbox event; one plan at a time is drafted for a brand and month. A plan asked for by a
    month kit (``month_kit_id``, backlog 3.4.4) is started by the kit's own workflow."""
    who = _person(ctx)
    brand = await _brand(session, brand_id)
    month = first_of(month)
    this_month = first_of((now or datetime.now(UTC)).astimezone(calendar.zone(brand)).date())
    if month < this_month:
        raise ProblemError(422, "month_passed", "plan this month or a later one")
    if _months_between(this_month, month) > MONTHS_AHEAD:
        raise ProblemError(
            422, "month_too_far", f"plan a month at most {MONTHS_AHEAD // 12} years ahead"
        )
    if not 1 <= entries_wanted <= 60:
        raise ProblemError(422, "validation_failed", "ask for 1 to 60 entries")
    kept = [c.strip() for c in constraints if c.strip()]
    if len(kept) > MAX_CONSTRAINTS or any(len(c) > 300 for c in kept):
        raise ProblemError(422, "validation_failed", "at most 30 constraints of 300 characters")
    if not await _active_objectives(session, brand_id):
        raise ProblemError(
            422, "no_active_objectives", "the planner needs at least one active objective"
        )
    busy = await session.scalar(
        select(MonthlyPlan.id).where(
            MonthlyPlan.brand_id == brand_id,
            MonthlyPlan.month == month,
            MonthlyPlan.status.in_(OPEN_PLAN),
        )
    )
    if busy is not None:
        raise ProblemError(
            409,
            "plan_in_progress",
            "a plan for this month is being drafted",
            {"plan_id": str(busy)},
        )
    plan = MonthlyPlan(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        month=month,
        entries_wanted=entries_wanted,
        constraints=kept,
        status="requested",
        requested_by=who,
        attempts=0,
        items=[],
        data_realm=await org_realm(session, ctx),
        month_kit_id=month_kit_id,
    )
    session.add(plan)
    await session.flush()
    data = {"brand_id": str(brand_id), "month": month.isoformat()}
    await audit.record(
        session,
        ctx,
        "monthly_plan.requested",
        "monthly_plan",
        plan.id,
        data
        | {
            "entries_wanted": entries_wanted,
            "constraints": len(kept),
            "month_kit_id": str(month_kit_id) if month_kit_id else None,
        },
    )
    if month_kit_id is None:
        await outbox.emit(session, ctx, REQUESTED, "monthly_plan", plan.id, data, brand_id=brand_id)
    return plan


async def get(session: AsyncSession, brand_id: UUID, plan_id: UUID) -> MonthlyPlan:
    plan = await session.get(MonthlyPlan, plan_id)
    if plan is None or plan.brand_id != brand_id:
        raise not_found("monthly plan")
    return plan


@dataclass(frozen=True)
class Listed:
    plan: MonthlyPlan
    request: ActionRequest | None


async def plans(
    session: AsyncSession,
    brand_id: UUID,
    *,
    month: date | None = None,
    statuses: Sequence[str] = (),
    plan_id: UUID | None = None,
    limit: int = 50,
) -> list[Listed]:
    """Newest first, with the gateway's decision when there is one."""
    query = (
        select(MonthlyPlan, ActionRequest)
        .outerjoin(ActionRequest, ActionRequest.id == MonthlyPlan.action_request_id)
        .where(MonthlyPlan.brand_id == brand_id)
        .order_by(MonthlyPlan.created_at.desc(), MonthlyPlan.id.desc())
        .limit(limit)
    )
    if month is not None:
        query = query.where(MonthlyPlan.month == first_of(month))
    if statuses:
        query = query.where(MonthlyPlan.status.in_(statuses))
    if plan_id is not None:
        query = query.where(MonthlyPlan.id == plan_id)
    rows = await session.execute(query)
    return [Listed(plan, request) for plan, request in rows]


async def one(session: AsyncSession, brand_id: UUID, plan_id: UUID) -> Listed:
    found = await plans(session, brand_id, plan_id=plan_id)
    if not found:
        raise not_found("monthly plan")
    return found[0]


# --- plans of a month kit ------------------------------------------------------------------


async def kit_strategy(session: AsyncSession, plan: MonthlyPlan) -> MarketingStrategy | None:
    """The strategy version drafted with the plan's month kit while it waits for the same
    approval: the plan may use its pillars, and can only be applied once it is approved."""
    if plan.month_kit_id is None:
        return None
    kit = await session.get(MonthKit, plan.month_kit_id)
    if kit is None or kit.strategy_id is None:
        return None
    strategy = await session.get(MarketingStrategy, kit.strategy_id)
    if strategy is None or strategy.status != "in_review":
        return None
    return strategy


async def _kit_live(session: AsyncSession, plan: MonthlyPlan) -> bool:
    if plan.month_kit_id is None:
        return False
    kit = await session.get(MonthKit, plan.month_kit_id)
    return kit is not None and kit.status in LIVE_KIT


# --- what the planner sees -----------------------------------------------------------------


# The most channels the planner is given (MonthlyPlanRequest.channels): there are more
# channels than that, so the brand's connected ones come first.
MAX_PLAN_CHANNELS = 12


async def _plan_channels(session: AsyncSession, plan: MonthlyPlan) -> list[str]:
    """Every calendar channel, those the brand has a connected account on (in the plan's
    realm) first, each group in calendar order, cut to what the planner takes."""
    connected = set(
        await session.scalars(
            select(IntegrationAccount.channel).where(
                IntegrationAccount.brand_id == plan.brand_id,
                IntegrationAccount.data_realm == plan.data_realm,
                IntegrationAccount.status == "connected",
            )
        )
    )
    ordered = sorted(calendar.CHANNEL_FORMATS, key=lambda c: c not in connected)
    return ordered[:MAX_PLAN_CHANNELS]


async def planner_input(
    session: AsyncSession, plan: MonthlyPlan, feedback: Sequence[str] = ()
) -> MonthlyPlanRequest:
    brand = await _brand(session, plan.brand_id)
    start, end = plan.month, last_of(plan.month)
    active = await _active_objectives(session, plan.brand_id)
    if not active:
        raise ProblemError(
            422, "no_active_objectives", "the planner needs at least one active objective"
        )
    weights = {
        item["objective_id"]: str(item["display_percent"])
        for item in (await objectives.current_weights(session, plan.brand_id)).items
    }
    targets = await objectives.targets_for(session, [o.id for o in active])

    pillars: dict[str, PlanPillar] = {}
    for day in (start, end):
        for strategy in await strategies.covering(session, plan.brand_id, day):
            for p in strategy.pillars:
                pillars.setdefault(
                    p["key"],
                    PlanPillar(
                        key=p["key"], name=p["name"], mix_target_pct=p.get("mix_target_pct")
                    ),
                )
    drafted = await kit_strategy(session, plan)
    for p in drafted.pillars if drafted is not None else []:
        pillars.setdefault(
            p["key"],
            PlanPillar(key=p["key"], name=p["name"], mix_target_pct=p.get("mix_target_pct")),
        )

    campaigns = await session.scalars(
        select(Campaign)
        .where(
            Campaign.brand_id == plan.brand_id,
            Campaign.data_realm == plan.data_realm,
            Campaign.status.not_in(("completed", "cancelled")),
            Campaign.start_date <= end,
            or_(Campaign.end_date.is_(None), Campaign.end_date >= start),
        )
        .order_by(Campaign.start_date, Campaign.name, Campaign.id)
        .limit(30)
    )
    opportunities = await session.scalars(
        select(ContentOpportunity)
        .where(
            ContentOpportunity.brand_id == plan.brand_id,
            ContentOpportunity.data_realm == plan.data_realm,
            ContentOpportunity.status == "accepted",
        )
        .order_by(ContentOpportunity.score.desc().nulls_last(), ContentOpportunity.id)
        .limit(30)
    )
    findings = list(
        await session.scalars(
            select(ResearchFinding)
            .where(
                ResearchFinding.brand_id == plan.brand_id,
                ResearchFinding.data_realm == plan.data_realm,
                ResearchFinding.status == "active",
            )
            .order_by(ResearchFinding.relevance.desc(), ResearchFinding.id)
            .limit(60)
        )
    )
    findings.sort(key=lambda f: (_GRADES.get(f.evidence_grade, 9), -f.relevance))
    planned = await calendar.entries(
        session,
        plan.brand_id,
        start=start,
        end=end,
        statuses=("idea", "planned", "in_production", "ready"),
        limit=200,
    )
    return MonthlyPlanRequest(
        brand_name=brand.name,
        timezone=brand.timezone,
        month=start,
        objectives=[
            PlanObjective(
                id=o.id,
                name=o.name,
                weight=weights.get(o.id),
                kpi_keys=sorted({t.kpi_key for t in targets[o.id]})[:20],
            )
            for o in active[:20]
        ],
        kpis=[PlanKpi(key=k.key, name=k.name) for k in kpi_registry().latest()[:60]],
        channels=[
            PlanChannel(channel=channel, formats=list(calendar.CHANNEL_FORMATS[channel]))
            for channel in await _plan_channels(session, plan)
        ],
        pillars=list(pillars.values())[:8],
        campaigns=[
            PlanCampaign(id=c.id, name=c.name, start_date=c.start_date, end_date=c.end_date)
            for c in campaigns
        ],
        opportunities=[
            PlanOpportunity(id=o.id, topic=o.topic, score=None if o.score is None else str(o.score))
            for o in opportunities
        ],
        findings=[
            PlanFinding(topic=f.topic, summary=f.summary[:1000], evidence_grade=f.evidence_grade)
            for f in findings[:30]
        ],
        already_planned=[e.topic for e in planned],
        entries_wanted=plan.entries_wanted,
        constraints=list(plan.constraints),
        feedback=list(feedback)[:120],
    )


# --- checking the planner's items ----------------------------------------------------------


def _fields(item: PlannedItem) -> calendar.Fields:
    return calendar.Fields(
        topic=item.topic,
        brief=item.brief or None,
        objective_id=item.objective_id,
        kpi_key=item.kpi_key,
        campaign_id=item.campaign_id,
        pillar_key=item.pillar_key,
        audience_segment_id=None,
        opportunity_id=item.opportunity_id,
        channel=item.channel,
        format=item.format,
        planned_local=datetime.combine(item.day, time.fromisoformat(item.time)),
    )


def _issue(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


async def _issues_of(
    session: AsyncSession,
    plan: MonthlyPlan,
    brand: Brand,
    item: PlannedItem,
    now: datetime,
    drafted: MarketingStrategy | None = None,
) -> list[dict[str, str]]:
    """``drafted``: the kit's strategy still in review. A pillar of it passes while the plan
    is drafted (the pillar check is the calendar's last, so everything else held)."""
    found: list[dict[str, str]] = []
    if first_of(item.day) != plan.month:
        found.append(
            _issue("outside_month", f"{day_label(item.day)} is not in {month_label(plan.month)}.")
        )
    fields = _fields(item)
    skipped = calendar.skipped_time(fields.planned_local, calendar.zone(brand))
    if skipped is not None:
        found.append(_issue("time_does_not_exist", skipped))
    elif calendar.to_instant(fields.planned_local, calendar.zone(brand)) <= now:
        when = f"{day_label(item.day)} at {item.time}"
        found.append(_issue("in_the_past", f"{when} has already passed."))
    try:
        await calendar.check_fields(session, plan.brand_id, fields)
    except ProblemError as e:
        waits = (
            e.code == "pillar_not_in_strategy"
            and drafted is not None
            and drafted.period_start <= item.day <= drafted.period_end
            and any(p.get("key") == item.pillar_key for p in drafted.pillars)
        )
        if not waits:
            found.append(_issue(e.code, e.title))
    return found


async def check_items(
    session: AsyncSession,
    plan: MonthlyPlan,
    items: Sequence[PlannedItem],
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """The items as stored on the plan, each with the issues the rules found."""
    brand = await _brand(session, plan.brand_id)
    moment = now or datetime.now(UTC)
    drafted = await kit_strategy(session, plan)
    out: list[dict[str, Any]] = []
    for item in items:
        issues = await _issues_of(session, plan, brand, item, moment, drafted)
        out.append(item.model_dump(mode="json") | {"issues": issues, "entry_id": None})
    return out


def valid(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [i for i in items if not i["issues"]]


def feedback(items: Sequence[dict[str, Any]]) -> list[str]:
    """What to tell the planner when it tries again: one line per issue."""
    lines = [f"Item '{i['key']}': {issue['message']}" for i in items for issue in i["issues"]]
    return lines[:120]


async def _drafting(session: AsyncSession, plan_id: UUID) -> MonthlyPlan:
    plan = await session.get(MonthlyPlan, plan_id, with_for_update=True)
    if plan is None:
        raise not_found("monthly plan")
    if plan.status not in OPEN_PLAN:
        raise ProblemError(409, f"plan_{plan.status}", f"the plan is {plan.status}")
    return plan


async def start_drafting(
    session: AsyncSession, ctx: OrgContext, plan_id: UUID, workflow_instance_id: UUID
) -> MonthlyPlan:
    plan = await _drafting(session, plan_id)
    if plan.status == "requested":
        plan.status = "drafting"
        plan.workflow_instance_id = workflow_instance_id
        await session.flush()
        await audit.record(
            session,
            ctx,
            "monthly_plan.drafting",
            "monthly_plan",
            plan.id,
            {"brand_id": str(plan.brand_id), "workflow_instance_id": str(workflow_instance_id)},
        )
    return plan


async def record_draft(
    session: AsyncSession,
    ctx: OrgContext,
    plan_id: UUID,
    execution_id: UUID,
    output: PlanOutput,
    now: datetime | None = None,
) -> MonthlyPlan:
    """Keeps the planner's attempt with each item's issues."""
    plan = await _drafting(session, plan_id)
    if plan.attempts >= MAX_ATTEMPTS:
        raise ProblemError(409, "attempts_used", "the planner has had its attempts")
    plan.attempts += 1
    plan.planner_execution_id = execution_id
    plan.summary = output.summary
    plan.items = await check_items(session, plan, output.items, now)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "monthly_plan.drafted",
        "monthly_plan",
        plan.id,
        {
            "brand_id": str(plan.brand_id),
            "attempt": plan.attempts,
            "planner_execution_id": str(execution_id),
            "items": len(plan.items),
            "valid": len(valid(plan.items)),
        },
    )
    return plan


async def _close(
    session: AsyncSession, ctx: OrgContext, plan: MonthlyPlan, status: str, reason: str | None
) -> MonthlyPlan:
    plan.status = status
    plan.reason = reason[:1000] if reason else None
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"monthly_plan.{status}",
        "monthly_plan",
        plan.id,
        {"brand_id": str(plan.brand_id), "reason": plan.reason},
    )
    return plan


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, plan_id: UUID, reason: str
) -> MonthlyPlan:
    """The planner could not run or gave no usable answer."""
    return await _close(session, ctx, await _drafting(session, plan_id), "failed", reason)


async def fail_with_kit(
    session: AsyncSession, ctx: OrgContext, plan: MonthlyPlan, reason: str
) -> MonthlyPlan:
    """The plan's month kit did not work and nothing of the plan can be approved: the plan
    stops waiting for a person too, with the kit's reason (one status on every page)."""
    if plan.status not in WAITING_PLAN or plan.month_kit_id is None:
        return plan
    return await _close(session, ctx, plan, "failed", reason)


async def escalate(session: AsyncSession, ctx: OrgContext, plan_id: UUID) -> MonthlyPlan:
    """Items still break the rules after the retry: a person sees why, and may approve the
    valid ones."""
    plan = await _drafting(session, plan_id)
    bad = len(plan.items) - len(valid(plan.items))
    total = len(plan.items)
    if total == 1:
        why = "Its one item still breaks the calendar's rules after a retry."
    else:
        verb = "breaks" if bad == 1 else "break"
        why = f"{bad} of {total} items still {verb} the calendar's rules after a retry."
    return await _close(session, ctx, plan, "escalated", why)


async def decide(
    session: AsyncSession,
    ctx: OrgContext,
    plan_id: UUID,
    review: BrandReview | None,
    *,
    agents: Registry | None = None,
) -> MonthlyPlan:
    """The gateway decides ``calendar.plan_month`` for a plan whose items all pass, as the
    planner's run (``ctx``). Allowed with a passing brand review: the entries are created
    as the planner's run. Waiting for a person: proposed. Denied: refused."""
    if ctx.actor_type != "agent" or ctx.actor_id is None:
        raise ProblemError(403, "agent_required", "the planner's run submits its plan")
    plan = await _drafting(session, plan_id)
    if plan.planner_execution_id != ctx.actor_id:
        raise ProblemError(409, "not_the_planner", "only the run that drafted the plan submits it")
    if not plan.items or len(valid(plan.items)) != len(plan.items):
        raise ProblemError(409, "plan_has_issues", "items break the rules: escalate instead")
    plan.review = None if review is None else review.model_dump(mode="json")

    agents = agents or agent_registry()
    ref = await _planner_ref(session, plan)
    definition = agents.by_ref(ref)
    if definition is None:
        raise ProblemError(409, "agent_unknown", f"{ref} is not in the agent registry")
    submitted = await governance.submit(
        session,
        ctx,
        governance.ActionRequestIn(
            brand_id=plan.brand_id,
            action_type=ACTION_TYPE,
            department=definition.department,
            idempotency_key=f"monthly-plan:{plan.id}:{plan.attempts}",
            payload={
                "plan_id": str(plan.id),
                "month": plan.month.isoformat(),
                "items": [i["key"] for i in plan.items],
            },
            target_ref={"monthly_plan_id": str(plan.id)},
        ),
        Requester("agent", ref),
        delegations=agents,
        open_approval=False,
    )
    request = submitted.request
    plan.action_request_id = request.id
    passed = review is not None and review.verdict == "pass"
    waits = request.decision in ("allow", "needs_approval") or (
        request.reasons and request.reasons[-1]["code"] == "advisory_only"
    )
    if plan.month_kit_id is not None and waits:
        # Never applied on its own: its pillars and ideas wait for the same approval.
        return await _close(session, ctx, plan, "proposed", KIT_WAITS)
    if request.decision == "allow" and passed:
        await _apply(session, ctx, plan, f"Planned by the AI planner for {month_label(plan.month)}")
        return await _close(session, ctx, plan, "applied", None)
    if (
        request.decision == "allow"
        or request.decision == "needs_approval"
        or (request.reasons and request.reasons[-1]["code"] == "advisory_only")
    ):
        why = _waiting_reason(review)
        return await _close(session, ctx, plan, "proposed", why)
    reasons = "; ".join(r["message"] for r in request.reasons)
    return await _close(session, ctx, plan, "refused", reasons or "the gateway refused the plan")


def _waiting_reason(review: BrandReview | None) -> str:
    if review is None:
        return "The Brand Guardian could not review the plan, so a person decides."
    if review.verdict != "pass":
        problems = "; ".join(i.rule for i in review.issues) or review.verdict
        return f"The Brand Guardian asked for changes: {problems}"
    return "The brand's autonomy level keeps monthly plans for a person to approve."


async def _planner_ref(session: AsyncSession, plan: MonthlyPlan) -> str:
    execution = (
        None
        if plan.planner_execution_id is None
        else await session.get(AgentExecution, plan.planner_execution_id)
    )
    if execution is None:
        raise ProblemError(409, "no_draft", "the planner has not drafted this plan")
    return f"{execution.agent_id}@{execution.agent_version}"


async def _apply(session: AsyncSession, ctx: OrgContext, plan: MonthlyPlan, reason: str) -> int:
    """Creates an entry for every item without issues, checking each again (a person may
    approve days later). Returns how many were made."""
    made = 0
    brand = await _brand(session, plan.brand_id)
    now = datetime.now(UTC)
    updated: list[dict[str, Any]] = []
    for stored in plan.items:
        item = dict(stored)
        if not item["issues"] and item.get("entry_id") is None:
            planned = PlannedItem.model_validate(
                {k: v for k, v in item.items() if k not in ("issues", "entry_id")}
            )
            issues = await _issues_of(session, plan, brand, planned, now)
            if issues:
                item["issues"] = issues
            else:
                entry = await calendar.create(
                    session,
                    ctx,
                    plan.brand_id,
                    _fields(planned),
                    status="planned",
                    reason=reason,
                    plan_id=plan.id,
                )
                item["entry_id"] = str(entry.id)
                made += 1
        updated.append(item)
    plan.items = updated
    await session.flush()
    return made


# --- people's decisions --------------------------------------------------------------------


async def _waiting(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, plan_id: UUID, with_kit: bool
) -> MonthlyPlan:
    _person(ctx)
    plan = await session.get(MonthlyPlan, plan_id, with_for_update=True)
    if plan is None or plan.brand_id != brand_id:
        raise not_found("monthly plan")
    if plan.status not in WAITING_PLAN:
        raise ProblemError(409, f"plan_{plan.status}", f"the plan is {plan.status}")
    if not with_kit and await _kit_live(session, plan):
        raise ProblemError(
            409,
            "part_of_month_kit",
            "this plan is part of a one-click month plan: approve or reject that instead",
            {"month_kit_id": str(plan.month_kit_id)},
        )
    return plan


async def _decided(
    session: AsyncSession,
    ctx: OrgContext,
    plan: MonthlyPlan,
    status: str,
    note: str | None,
    made: int,
) -> MonthlyPlan:
    plan.status = status
    plan.decided_by = _person(ctx)
    plan.decided_at = datetime.now(UTC)
    plan.note = note.strip()[:1000] if note and note.strip() else None
    await session.flush()
    await audit.record(
        session,
        ctx,
        "monthly_plan.approved" if status == "applied" else "monthly_plan.rejected",
        "monthly_plan",
        plan.id,
        {"brand_id": str(plan.brand_id), "entries_created": made},
    )
    return plan


async def approve(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    plan_id: UUID,
    *,
    note: str | None = None,
    with_kit: bool = False,
) -> MonthlyPlan:
    """The valid items become entries in the person's name (422 ``nothing_to_apply`` when
    none is valid any more). A plan of a month kit that still waits is decided with its kit
    (``with_kit``, by ``mos.planning.month_kits``); alone it answers 409."""
    plan = await _waiting(session, ctx, brand_id, plan_id, with_kit)
    made = await _apply(session, ctx, plan, f"From the monthly plan for {month_label(plan.month)}")
    if made == 0:
        raise ProblemError(
            422, "nothing_to_apply", "no item of this plan meets the calendar's rules now"
        )
    return await _decided(session, ctx, plan, "applied", note, made)


async def reject(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    plan_id: UUID,
    *,
    note: str | None = None,
    with_kit: bool = False,
) -> MonthlyPlan:
    plan = await _waiting(session, ctx, brand_id, plan_id, with_kit)
    return await _decided(session, ctx, plan, "rejected", note, 0)


async def entries_of(session: AsyncSession, plan_id: UUID) -> list[CalendarEntry]:
    rows = await session.scalars(
        select(CalendarEntry)
        .where(CalendarEntry.plan_id == plan_id)
        .order_by(CalendarEntry.planned_at, CalendarEntry.id)
    )
    return list(rows)
