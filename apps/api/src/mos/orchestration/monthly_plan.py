"""The monthly plan workflow's steps (backlog 3.4.3; ``MonthlyPlan`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the requested plan, marks the plan drafting
   and adds the CMO monthly planner's task with what it may plan with. Without an active
   planner version (it needs a passing evaluation first) the plan fails at once, saying so.
2. The planner runs as an ``AgentTask`` workflow.
3. ``check`` keeps the planner's attempt on the plan with every item checked in code. When
   some items break the rules, or the summary or a rationale has a number the planner's
   input did not show (flagged by the output check), the draft goes back
   (``revision_required``) and the planner is asked once more with the reasons; when they
   still do, the plan is escalated to a person.
   When every item passes, the Brand Guardian gets the plan to review.
4. ``decide`` acts on the plan as the planner's run: the Action Gateway decides
   ``calendar.plan_month`` (mos.planning.monthly.decide). The guardian's verdict moves the
   planner's task as in the weekly review (the reviewing agent acts, never the planner).
5. The instance ends in ``qa_review`` (people read the plan) or, for a plan that failed or
   was refused, ``cancelled`` with the reason.

A planner that cannot run, or gives no usable answer, fails the plan with the reason, so a
person can ask again. Credits (mos.plans.credits): a plan is paid once, for the planner's
first draft; the retry's charge is given back at once, and a plan that fails, or is
escalated with no item that keeps to the rules, gives back everything it was charged.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from typing import Final
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import BrandReview, BrandReviewRequest
from mos.agents.contracts import MonthlyPlan as PlanOutput
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.brand.service import brand_rules
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.orchestration import agent_tasks
from mos.orchestration.types import MonthlyPlanRunRequest, MonthlyPlanStep
from mos.orchestration.weekly_review import claims_valid_during
from mos.planning import monthly
from mos.planning.models import OPEN_PLAN, MonthlyPlan
from mos.plans import credits
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "monthly_plan"
DEFINITION_VERSION: Final = 1
GUARDIAN: Final = "d5.brand_guardian"
NO_PLANNER: Final = (
    "The CMO monthly planner has no active version yet: it needs a passing evaluation "
    "before it can plan."
)
NO_ANSWER: Final = "The planner gave no usable plan."
NO_INPUT: Final = "What the planner needs does not fit its input contract."


def _done(plan: MonthlyPlan) -> MonthlyPlanStep:
    return MonthlyPlanStep(
        next="done", status=plan.status, attempts=plan.attempts, reason=plan.reason
    )


async def _plan(session: AsyncSession, plan_id: UUID) -> MonthlyPlan:
    plan = await session.get(MonthlyPlan, plan_id)
    if plan is None:
        raise not_found("monthly plan")
    return plan


async def _instance(session: AsyncSession, plan: MonthlyPlan) -> WorkflowInstance | None:
    if plan.workflow_instance_id is None:
        return None
    return await session.get(WorkflowInstance, plan.workflow_instance_id, with_for_update=True)


async def _tasks(session: AsyncSession, instance_id: UUID) -> dict[str, Task]:
    rows = await session.scalars(select(Task).where(Task.workflow_instance_id == instance_id))
    return {t.key: t for t in rows}


async def _output(session: AsyncSession, task_id: UUID) -> AgentExecution | None:
    """The task's latest successful run, if the agent produced an output."""
    return await session.scalar(
        select(AgentExecution)
        .where(AgentExecution.task_id == task_id, AgentExecution.status == "succeeded")
        .order_by(AgentExecution.created_at.desc(), AgentExecution.id.desc())
        .limit(1)
    )


async def _assigned(
    session: AsyncSession,
    ctx: OrgContext,
    instance: WorkflowInstance,
    key: str,
    agent_key: str,
    payload: BaseModel,
) -> Task:
    existing = (await _tasks(session, instance.id)).get(key)
    if existing is not None:
        return existing
    task = await agent_tasks.add_agent_task(
        session, ctx, instance, key=key, agent_key=agent_key, payload=payload
    )
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return task


async def _end(session: AsyncSession, ctx: OrgContext, plan: MonthlyPlan) -> MonthlyPlanStep:
    """Leaves the instance for people to read, or cancelled when nothing came of it."""
    instance = await _instance(session, plan)
    if instance is not None and instance.state == "in_progress":
        if plan.status in ("failed", "refused"):
            why = workflow.Evidence(reason=(plan.reason or plan.status)[:500])
            await workflow.transition(session, ctx, instance, "cancelled", why)
        else:
            await workflow.transition(session, ctx, instance, "qa_review")
        if plan.status in ("failed", "refused") or (
            plan.status == "escalated" and not monthly.valid(plan.items)
        ):
            # Nothing a person can approve: the plan's credits are given back (t5-06).
            await agent_tasks.give_back(session, ctx, instance, agent_tasks.NOTHING_CAME)
    return _done(plan)


async def _give_back(s: AsyncSession, ctx: OrgContext, runs: list[UUID], why: str) -> None:
    """Refunds what the planner's runs were charged (``agent:<run>``, mos.agents.runtime),
    once each: a run that was not charged gives back nothing."""
    for run in runs:
        await credits.refund(s, ctx, key=f"agent:{run}", by="monthly plan", reason=why)


async def _planner_runs(session: AsyncSession, plan: MonthlyPlan) -> list[UUID]:
    """The planner's succeeded runs for the plan: one per draft task."""
    if plan.workflow_instance_id is None:
        return []
    drafts = [
        t.id
        for t in (await _tasks(session, plan.workflow_instance_id)).values()
        if t.key.startswith("draft-")
    ]
    if not drafts:
        return []
    rows = await session.scalars(
        select(AgentExecution.id).where(
            AgentExecution.task_id.in_(drafts), AgentExecution.status == "succeeded"
        )
    )
    return list(rows)


async def _fail(
    session: AsyncSession, ctx: OrgContext, plan: MonthlyPlan, reason: str
) -> MonthlyPlanStep:
    plan = await monthly.mark_failed(session, ctx, plan.id, reason)
    await _give_back(session, ctx, await _planner_runs(session, plan), "the month plan failed")
    return await _end(session, ctx, plan)


async def _draft(
    session: AsyncSession,
    ctx: OrgContext,
    instance: WorkflowInstance,
    plan: MonthlyPlan,
    feedback: list[str],
) -> MonthlyPlanStep:
    """The planner's next attempt, as a task."""
    try:
        definition = agent_tasks.definition_for(monthly.PLANNER)
    except ValueError:
        return await _fail(session, ctx, plan, NO_PLANNER)
    try:
        payload = await monthly.planner_input(session, plan, feedback)
        task = await _assigned(
            session, ctx, instance, f"draft-{plan.attempts + 1}", definition.ref, payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, plan, problem.title)
    except InputContractError:
        return await _fail(session, ctx, plan, NO_INPUT)
    return MonthlyPlanStep(
        next="draft", task_id=task.id, status=plan.status, attempts=plan.attempts
    )


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: MonthlyPlanRunRequest, run_ref: str
) -> MonthlyPlanStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    plan = await _plan(session, request.plan_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        first = (await _tasks(session, existing.id)).get("draft-1")
        if first is not None and plan.status in OPEN_PLAN:
            return MonthlyPlanStep(next="draft", task_id=first.id, status=plan.status)
        return _done(plan)
    if plan.status != "requested":
        return _done(plan)
    instance = await workflow.create_instance(
        session,
        ctx,
        brand_id=plan.brand_id,
        definition_key=DEFINITION_KEY,
        definition_version=DEFINITION_VERSION,
        trigger_type="event",
        trigger_ref=f"monthly_plan:{plan.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    plan = await monthly.start_drafting(session, ctx, plan.id, instance.id)
    return await _draft(session, ctx, instance, plan, [])


def _review_text(plan: MonthlyPlan) -> str:
    """Everything the plan page shows people in the planner's words, rationales included."""
    lines = [plan.summary or ""]
    for item in plan.items:
        lines.append(
            f"- {item['day']} {item['time']}, {item['channel']} {item['format']}: "
            f"{item['topic']}. {item['brief']} Why: {item.get('rationale') or ''}"
        )
    return "\n".join(lines)[:20_000]


def _number_feedback(execution: AgentExecution) -> list[str]:
    """What to tell the planner about numbers in its words that its input did not show
    (``unsupported_number`` flags of ``mos.agents.validation``): a plan shown as passed must
    not carry forecasts or results nobody measured."""
    issues = (execution.validation or {}).get("issues", [])
    return [
        f'{i["path"]}: the number "{i["detail"]}" is not in what you were given; leave it '
        "out or use one from the input."
        for i in issues
        if i.get("code") == "unsupported_number"
    ][:30]


async def check(
    session: AsyncSession,
    ctx: OrgContext,
    request: MonthlyPlanRunRequest,
    task_id: UUID,
) -> MonthlyPlanStep:
    """Keeps the planner's attempt and says what runs next. The Brand Guardian is given the
    claims valid on any day of the plan's own month (not the claims valid today)."""
    plan = await _plan(session, request.plan_id)
    if plan.status not in OPEN_PLAN:
        return _done(plan)
    task = await session.get(Task, task_id, with_for_update=True)
    instance = await _instance(session, plan)
    if task is None or instance is None:
        raise not_found("task")
    execution = await _output(session, task.id)
    if execution is None:
        why = task.state_reason or NO_ANSWER
        return await _fail(session, ctx, plan, f"The planner could not draft the plan. {why}")
    if plan.planner_execution_id != execution.id:
        output = PlanOutput.model_validate(execution.output)
        plan = await monthly.record_draft(session, ctx, plan.id, execution.id, output)
        if plan.attempts > 1:
            # The retry is the app's, not a new ask: the plan was paid for once.
            await _give_back(session, ctx, [execution.id], "a retry of the same month plan")

    reasons = monthly.feedback(plan.items) + _number_feedback(execution)
    if not reasons:
        guidelines, banned = await brand_rules(session, plan.brand_id)
        review = BrandReviewRequest(
            content=_review_text(plan),
            channel="content calendar",
            guidelines=guidelines,
            approved_claims=await claims_valid_during(
                session, plan.brand_id, plan.month, monthly.last_of(plan.month)
            ),
            banned_terms=banned,
        )
        try:
            guardian = await _assigned(
                session, ctx, instance, f"review-{plan.attempts}", GUARDIAN, review
            )
        except ValueError:
            # No active Brand Guardian: a person decides without its review.
            return await decide(session, ctx, request, None)
        return MonthlyPlanStep(
            next="review", task_id=guardian.id, status=plan.status, attempts=plan.attempts
        )

    if task.state == "qa_review":
        # Code found the issues, so the system sends the draft back, with the first reasons.
        held = workflow.Evidence(reason="; ".join(reasons)[:500])
        await workflow.transition(session, ctx, task, "revision_required", held)
    if plan.attempts < monthly.MAX_ATTEMPTS:
        return await _draft(session, ctx, instance, plan, reasons)
    plan = await monthly.escalate(session, ctx, plan.id)
    if not monthly.valid(plan.items):
        # Nothing in it can be approved: the plan did not work, so it costs nothing.
        why = "the month plan did not work"
        await _give_back(session, ctx, await _planner_runs(session, plan), why)
    return await _end(session, ctx, plan)


async def decide(
    session: AsyncSession,
    ctx: OrgContext,
    request: MonthlyPlanRunRequest,
    review_task_id: UUID | None,
) -> MonthlyPlanStep:
    """The gateway decides the plan as the planner's run, with the guardian's verdict (none
    when the guardian could not review it)."""
    plan = await _plan(session, request.plan_id)
    if plan.status not in OPEN_PLAN:
        return _done(plan)
    planner_run = plan.planner_execution_id
    if planner_run is None:
        raise ProblemError(409, "no_draft", "the planner has not drafted this plan")
    reviewed = None if review_task_id is None else await _output(session, review_task_id)
    review = None if reviewed is None else BrandReview.model_validate(reviewed.output)
    agent = OrgContext(org_id=plan.organization_id, actor_type="agent", actor_id=planner_run)
    plan = await monthly.decide(session, agent, plan.id, review, agents=agent_tasks.agents())

    if reviewed is not None and review is not None:
        await _verdict(session, planner_run, reviewed, review)
    return await _end(session, ctx, plan)


async def _verdict(
    session: AsyncSession, planner_run: UUID, reviewed: AgentExecution, review: BrandReview
) -> None:
    """Moves the planner's task as the reviewing agent, never the planner, so the state
    history shows who decided (as in the weekly review)."""
    drafted = await session.get(AgentExecution, planner_run)
    if drafted is None or drafted.task_id is None:
        return
    task = await session.get(Task, drafted.task_id, with_for_update=True)
    if task is None or task.state != "qa_review":
        return
    reviewer = OrgContext(org_id=task.organization_id, actor_type="agent", actor_id=reviewed.id)
    problems = "; ".join(f"{i.severity}: {i.rule}" for i in review.issues)
    match review.verdict:
        case "pass":
            await workflow.transition(session, reviewer, task, "approved")
        case "revise":
            why = workflow.Evidence(reason=f"Brand review: {problems}"[:500])
            await workflow.transition(session, reviewer, task, "revision_required", why)
        case "reject":
            why = workflow.Evidence(reason=f"Brand review rejected it: {problems}"[:500])
            await workflow.transition(session, reviewer, task, "rejected", why)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: MonthlyPlanRunRequest, reason: str
) -> MonthlyPlanStep:
    """The workflow itself failed: the plan stops drafting, so a person can ask again."""
    plan = await _plan(session, request.plan_id)
    if plan.status not in OPEN_PLAN:
        return _done(plan)
    return await _fail(session, ctx, plan, reason)
