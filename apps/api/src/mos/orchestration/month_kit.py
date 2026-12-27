"""The month kit workflow's steps (backlog 3.4.4, "Plan my month"; ``MonthKit`` in
workflows.py). The kit's idea request and monthly plan were made when the person asked
(mos.planning.month_kits.request); the workflow runs them, with the strategist in between:

1. ``prepare`` opens a ``workflow_instance`` for the kit and marks it working. The workflow
   then runs the kit's ``OpportunitySuggestion`` as a child workflow, when it has one.
2. ``strategy`` keeps how the ideas step went and decides the strategy step: skipped with
   the reason (an approved strategy covers the month, one is being written, the strategist
   has no active version), or the CMO strategist's task, which runs as an ``AgentTask``.
3. ``calendar`` keeps the strategist's draft as a strategy version in review, tells the
   planner the goal and the idea topics, and names the plan the workflow then runs as a
   ``MonthlyPlan`` child workflow.
4. ``finish`` marks the kit ready for the person's one approval, or failed when nothing
   waits. The instance ends in ``qa_review``, or ``cancelled`` with the reason.

A step that cannot run never stops the steps after it. Every step is idempotent: Temporal
may run an activity again after it committed.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import StrategyDraft
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.orchestration import agent_tasks
from mos.orchestration.types import MonthKitRunRequest, MonthKitStep
from mos.planning import month_kits
from mos.planning.models import OPEN_KIT, MonthKit
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "month_kit"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "strategy"
NO_ANSWER: Final = "The AI strategy writer gave no usable draft."
NO_INPUT: Final = "What the AI strategy writer needs does not fit its input."


async def _kit(session: AsyncSession, kit_id: UUID) -> MonthKit:
    kit = await session.get(MonthKit, kit_id)
    if kit is None:
        raise not_found("month plan")
    return kit


async def _step(session: AsyncSession, kit: MonthKit, task_id: UUID | None = None) -> MonthKitStep:
    plan = await month_kits.plan_of(session, kit)
    return MonthKitStep(
        status=kit.status,
        suggestion_id=kit.suggestion_id,
        plan_id=None if plan is None else plan.id,
        task_id=task_id,
        reason=kit.reason,
    )


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: MonthKitRunRequest, run_ref: str
) -> MonthKitStep:
    """``run_ref`` names the Temporal run; preparing the same run again changes nothing."""
    kit = await _kit(session, request.kit_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None or kit.status != "requested":
        return await _step(session, kit)
    instance = await workflow.create_instance(
        session,
        ctx,
        brand_id=kit.brand_id,
        definition_key=DEFINITION_KEY,
        definition_version=DEFINITION_VERSION,
        trigger_type="event",
        trigger_ref=f"month_kit:{kit.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    kit = await month_kits.start(session, ctx, kit.id, instance.id)
    return await _step(session, kit)


async def strategy(
    session: AsyncSession, ctx: OrgContext, request: MonthKitRunRequest
) -> MonthKitStep:
    """After the ideas: the strategist's task to run, or none when the step is skipped."""
    kit = await month_kits.ideas_finished(session, ctx, request.kit_id)
    if kit.status not in OPEN_KIT or kit.workflow_instance_id is None:
        return await _step(session, kit)
    existing = await session.scalar(
        select(Task).where(
            Task.workflow_instance_id == kit.workflow_instance_id, Task.key == TASK_KEY
        )
    )
    if existing is not None:
        return await _step(session, kit, existing.id if kit.strategy_id is None else None)
    if kit.steps["strategy"]["status"] != "waiting":
        return await _step(session, kit)
    skip = await month_kits.strategy_skip_reason(session, kit)
    if skip is not None:
        return await _step(
            session, await month_kits.skip_strategy(session, kit.id, "skipped", skip)
        )
    try:
        definition = agent_tasks.definition_for(month_kits.STRATEGIST)
    except ValueError:
        kit = await month_kits.skip_strategy(session, kit.id, "skipped", month_kits.NO_STRATEGIST)
        return await _step(session, kit)
    instance = await session.get(WorkflowInstance, kit.workflow_instance_id, with_for_update=True)
    if instance is None:
        raise not_found("workflow instance")
    try:
        payload = await month_kits.strategist_input(session, kit)
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key=TASK_KEY, agent_key=definition.ref, payload=payload
        )
    except ProblemError as problem:
        kit = await month_kits.skip_strategy(session, kit.id, "failed", problem.title)
        return await _step(session, kit)
    except InputContractError:
        kit = await month_kits.skip_strategy(session, kit.id, "failed", NO_INPUT)
        return await _step(session, kit)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    kit = await month_kits.strategy_running(session, kit.id)
    return await _step(session, kit, task.id)


async def calendar(
    session: AsyncSession, ctx: OrgContext, request: MonthKitRunRequest, task_id: UUID | None
) -> MonthKitStep:
    """After the strategist (``task_id``, none when its step was skipped): keeps its draft,
    briefs the planner, and names the plan to draft (none when it no longer waits)."""
    kit = await _kit(session, request.kit_id)
    if kit.status not in OPEN_KIT:
        return (await _step(session, kit)).model_copy(update={"plan_id": None})
    waiting = kit.strategy_id is None and kit.steps["strategy"]["status"] == "running"
    if task_id is not None and waiting:
        kit = await _keep_draft(session, kit, task_id)
    plan = await month_kits.brief_planner(session, kit.id)
    step = await _step(session, kit)
    return step.model_copy(update={"plan_id": None if plan is None else plan.id})


async def _keep_draft(session: AsyncSession, kit: MonthKit, task_id: UUID) -> MonthKit:
    task = await session.get(Task, task_id)
    if task is None:
        raise not_found("task")
    execution = await session.scalar(
        select(AgentExecution)
        .where(AgentExecution.task_id == task.id, AgentExecution.status == "succeeded")
        .order_by(AgentExecution.created_at.desc(), AgentExecution.id.desc())
        .limit(1)
    )
    if execution is None:
        why = task.state_reason or NO_ANSWER
        return await month_kits.skip_strategy(
            session, kit.id, "failed", f"The AI strategy writer could not draft it. {why}"
        )
    draft = StrategyDraft.model_validate(execution.output)
    return await month_kits.record_strategy(session, kit.id, execution.id, draft, datetime.now(UTC))


async def finish(
    session: AsyncSession, ctx: OrgContext, request: MonthKitRunRequest
) -> MonthKitStep:
    kit = await month_kits.finish(session, ctx, request.kit_id)
    return await _end(session, ctx, kit)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: MonthKitRunRequest, reason: str
) -> MonthKitStep:
    """The workflow itself failed: the kit stops, so a person can ask again."""
    kit = await month_kits.mark_failed(session, ctx, request.kit_id, reason)
    return await _end(session, ctx, kit)


async def _end(session: AsyncSession, ctx: OrgContext, kit: MonthKit) -> MonthKitStep:
    """Leaves the instance for people to read, or cancelled when nothing came of it."""
    if kit.workflow_instance_id is not None:
        instance = await session.get(
            WorkflowInstance, kit.workflow_instance_id, with_for_update=True
        )
        if instance is not None and instance.state == "in_progress":
            if kit.status == "failed":
                why = workflow.Evidence(reason=(kit.reason or "failed")[:500])
                await workflow.transition(session, ctx, instance, "cancelled", why)
                await agent_tasks.give_back(session, ctx, instance, agent_tasks.NOTHING_CAME)
            else:
                await workflow.transition(session, ctx, instance, "qa_review")
    return await _step(session, kit)
