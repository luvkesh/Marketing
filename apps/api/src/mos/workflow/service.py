"""Creating workflows and tasks and moving them through the state machine. Every change is
one transaction with its audit event and its outbox event."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.governance import approvals
from mos.governance.models import ActionRequest
from mos.outbox import service as outbox
from mos.workflow import state_machine as sm
from mos.workflow.models import TRIGGER_TYPES, Task, TaskDependency, WorkflowInstance


@dataclass(frozen=True)
class Evidence:
    """What a guarded step needs: a reason for holds and exits, the Action Gateway's
    decision before anything runs, and the proof that it ran."""

    reason: str | None = None
    action_request_id: UUID | None = None
    verification_ref: str | None = None


class LoopGuardError(ValueError):
    pass


class ConcurrentChangeError(RuntimeError):
    """Someone else moved the item first; reload it and decide again."""


def actor_ref(ctx: OrgContext) -> str:
    return f"{ctx.actor_type}:{ctx.actor_id}"


async def create_instance(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    brand_id: UUID,
    definition_key: str,
    definition_version: int,
    trigger_type: str,
    trigger_ref: str | None = None,
    parent_id: UUID | None = None,
) -> WorkflowInstance:
    if trigger_type not in TRIGGER_TYPES:
        raise ValueError(f"unknown trigger type {trigger_type!r}")
    instance = WorkflowInstance(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        definition_key=definition_key,
        definition_version=definition_version,
        trigger_type=trigger_type,
        trigger_ref=trigger_ref,
        parent_id=parent_id,
        state="draft",
        created_by=actor_ref(ctx),
    )
    session.add(instance)
    await session.flush()
    data = {"definition": f"{definition_key}@{definition_version}", "trigger": trigger_type}
    await audit.record(session, ctx, "workflow.created", "workflow_instance", instance.id, data)
    await outbox.emit(
        session,
        ctx,
        "workflow.created",
        "workflow_instance",
        instance.id,
        {**data, "state": "draft"},
        brand_id=brand_id,
    )
    return instance


async def add_task(
    session: AsyncSession,
    ctx: OrgContext,
    instance: WorkflowInstance,
    *,
    key: str,
    agent_key: str | None = None,
    depends_on: Sequence[UUID] = (),
    input: dict[str, Any] | None = None,
    input_contract: str | None = None,
) -> Task:
    """A task can only depend on tasks that already exist in the same workflow, so the graph
    can never have a cycle. Depth and count are capped (loop guards). ``input`` is the agent's
    input, already validated against ``input_contract`` by the caller."""
    if (input is None) != (input_contract is None):
        raise ValueError("a task input needs its contract, and a contract needs an input")
    if instance.state in sm.TERMINAL:
        raise sm.InvalidTransitionError(instance.state, "draft", "the workflow has ended")
    count = await session.scalar(
        select(func.count()).where(Task.workflow_instance_id == instance.id)
    )
    if (count or 0) >= sm.MAX_TASKS_PER_WORKFLOW:
        raise LoopGuardError(f"a workflow has at most {sm.MAX_TASKS_PER_WORKFLOW} tasks")
    parents = list(
        await session.scalars(select(Task).where(Task.id.in_(list(depends_on))))
        if depends_on
        else []
    )
    if len(parents) != len(set(depends_on)) or any(
        p.workflow_instance_id != instance.id for p in parents
    ):
        raise ValueError("a task can only depend on tasks of the same workflow")
    depth = 1 + max((p.depth for p in parents), default=0)
    if depth > sm.MAX_DEPTH:
        raise LoopGuardError(f"tasks can be at most {sm.MAX_DEPTH} levels deep")
    task = Task(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=instance.brand_id,
        workflow_instance_id=instance.id,
        key=key,
        agent_key=agent_key,
        depth=depth,
        state="draft",
        created_by=actor_ref(ctx),
        input=input,
        input_contract=input_contract,
    )
    session.add(task)
    await session.flush()
    for parent in parents:
        session.add(
            TaskDependency(
                organization_id=ctx.org_id, task_id=task.id, depends_on_task_id=parent.id
            )
        )
    await session.flush()
    data = {
        "workflow_instance_id": str(instance.id),
        "key": key,
        "agent": agent_key,
        "input_contract": input_contract,
        "depends_on": len(parents),
    }
    await audit.record(session, ctx, "task.created", "task", task.id, data)
    driver = {"driver": instance.temporal_workflow_id} if instance.temporal_workflow_id else {}
    await outbox.emit(
        session,
        ctx,
        "task.created",
        "task",
        task.id,
        {**data, "state": "draft", **driver},
        brand_id=instance.brand_id,
    )
    return task


async def transition(
    session: AsyncSession,
    ctx: OrgContext,
    item: WorkflowInstance | Task,
    target: str,
    evidence: Evidence = Evidence(),
) -> WorkflowInstance | Task:
    current = item.state
    move = sm.plan(current, target, item.held_from)
    step = (current, target)

    def refuse(why: str) -> sm.InvalidTransitionError:
        return sm.InvalidTransitionError(current, target, why)

    if target in sm.NEEDS_REASON and not (evidence.reason and evidence.reason.strip()):
        raise refuse("a reason is required")
    if step in sm.NEEDS_REVIEWER_NOT_CREATOR and actor_ref(ctx) == item.created_by:
        raise refuse("the creator cannot approve their own work")
    if step in sm.NEEDS_PERSON_APPROVAL:
        if ctx.actor_type != "user" or "approvals.decide" not in ctx.permissions:
            raise refuse("only a person who can decide approvals can approve")
        if actor_ref(ctx) == item.created_by:
            raise refuse("the creator cannot approve their own work")
    if step in sm.NEEDS_ALLOWED_ACTION and (why := await _not_allowed(session, item, evidence)):
        raise refuse(why)
    if step in sm.NEEDS_VERIFICATION and not (
        evidence.verification_ref and evidence.verification_ref.strip()
    ):
        raise refuse("completion needs the platform's confirmation (verification_ref)")
    if isinstance(item, Task) and target == "revision_required":
        if item.revisions >= sm.MAX_REVISIONS:
            raise refuse(f"{sm.MAX_REVISIONS} revisions reached; escalate to a person")
        item.revisions += 1

    item.state = move.target
    item.held_from = move.held_from
    item.state_reason = evidence.reason
    try:
        await session.flush()
    except StaleDataError:
        raise ConcurrentChangeError("changed by someone else; reload and try again") from None

    kind = "workflow_instance" if isinstance(item, WorkflowInstance) else "task"
    prefix = "workflow" if kind == "workflow_instance" else "task"
    data: dict[str, str | None] = {"from": current, "to": target}
    if isinstance(item, Task):
        data["workflow_instance_id"] = str(item.workflow_instance_id)
    if evidence.action_request_id:
        data["action_request_id"] = str(evidence.action_request_id)
    if evidence.verification_ref:
        data["verification_ref"] = evidence.verification_ref
    await audit.record(
        session, ctx, f"{prefix}.transition", kind, item.id, {**data, "reason": evidence.reason}
    )
    driver = await _driver(session, item)
    await outbox.emit(
        session,
        ctx,
        f"{prefix}.state_changed",
        kind,
        item.id,
        {**data, "driver": driver} if driver else data,
        brand_id=item.brand_id,
    )
    return item


async def _driver(session: AsyncSession, item: WorkflowInstance | Task) -> str | None:
    """The Temporal workflow that drives the item's run, if one claimed it: events carry it,
    so the relay can wake that workflow without reading the database."""
    if isinstance(item, WorkflowInstance):
        return item.temporal_workflow_id
    driver: str | None = await session.scalar(
        select(WorkflowInstance.temporal_workflow_id).where(
            WorkflowInstance.id == item.workflow_instance_id
        )
    )
    return driver


async def _not_allowed(
    session: AsyncSession, item: WorkflowInstance | Task, evidence: Evidence
) -> str | None:
    """Why the Action Gateway has not allowed this to run, or None when it has: ``allow``,
    or ``needs_approval`` with a person's approval of that payload."""
    if evidence.action_request_id is None:
        return "nothing runs without an Action Gateway decision (action_request_id)"
    request = await session.get(ActionRequest, evidence.action_request_id)
    if request is None or request.brand_id != item.brand_id:
        return "the Action Gateway decision was not found for this brand"
    if request.decision == "needs_approval":
        problem = approvals.refusal(request, await approvals.for_request(session, request.id))
        return problem.title if problem else None
    if request.decision != "allow":
        return f"the Action Gateway decided {request.decision}"
    return None


# --- runs: reading and holding (backlog 2.2.6) ---------------------------------------------

RunStatus = Literal["active", "held", "ended", "all"]


@dataclass(frozen=True)
class RunSummary:
    instance: WorkflowInstance
    # Tasks per state.
    tasks: dict[str, int]


def _status_filter(status: RunStatus) -> list[Any]:
    if status == "active":
        return [WorkflowInstance.state.in_(sorted(sm.ACTIVE))]
    if status == "held":
        return [WorkflowInstance.state.in_(sorted(sm.HOLDS))]
    if status == "ended":
        return [WorkflowInstance.state.in_(sorted(sm.TERMINAL))]
    return []


async def list_runs(
    session: AsyncSession, brand_id: UUID, status: RunStatus = "all", limit: int = 50
) -> list[RunSummary]:
    """A brand's workflow runs, newest first, with how many tasks are in each state."""
    instances = list(
        await session.scalars(
            select(WorkflowInstance)
            .where(WorkflowInstance.brand_id == brand_id, *_status_filter(status))
            .order_by(WorkflowInstance.created_at.desc(), WorkflowInstance.id.desc())
            .limit(limit)
        )
    )
    counts: dict[UUID, dict[str, int]] = {i.id: {} for i in instances}
    if instances:
        rows = await session.execute(
            select(Task.workflow_instance_id, Task.state, func.count())
            .where(Task.workflow_instance_id.in_(list(counts)))
            .group_by(Task.workflow_instance_id, Task.state)
        )
        for instance_id, state, n in rows:
            counts[instance_id][state] = n
    return [RunSummary(i, counts[i.id]) for i in instances]


@dataclass(frozen=True)
class RunGraph:
    instance: WorkflowInstance
    # By depth, then key: the order the graph view lays them out in.
    tasks: list[Task]
    # Task id -> the ids of the tasks it waits for.
    depends_on: dict[UUID, list[UUID]]


async def load_run(session: AsyncSession, brand_id: UUID, instance_id: UUID) -> RunGraph | None:
    instance = await session.get(WorkflowInstance, instance_id)
    if instance is None or instance.brand_id != brand_id:
        return None
    tasks = list(
        await session.scalars(
            select(Task)
            .where(Task.workflow_instance_id == instance_id)
            .order_by(Task.depth, Task.key)
        )
    )
    depends_on: dict[UUID, list[UUID]] = {t.id: [] for t in tasks}
    if tasks:
        edges = await session.execute(
            select(TaskDependency.task_id, TaskDependency.depends_on_task_id).where(
                TaskDependency.task_id.in_(list(depends_on))
            )
        )
        for task_id, parent in edges:
            depends_on[task_id].append(parent)
    return RunGraph(instance, tasks, depends_on)


async def runs_of_tasks(
    session: AsyncSession, task_ids: Sequence[UUID]
) -> dict[UUID, tuple[UUID, str]]:
    """The run and task key of each task, for linking an agent's work to its run."""
    if not task_ids:
        return {}
    rows = await session.execute(
        select(Task.id, Task.workflow_instance_id, Task.key).where(Task.id.in_(list(task_ids)))
    )
    return {task_id: (run_id, key) for task_id, run_id, key in rows}


async def pause_run(
    session: AsyncSession, ctx: OrgContext, instance: WorkflowInstance, reason: str
) -> WorkflowInstance:
    """Holds a run: the task graph starts nothing new until it is resumed. Tasks already
    running finish (their model calls are paid for); the Action Gateway's pause switches
    are what stop external actions."""
    moved = await transition(session, ctx, instance, "paused", Evidence(reason=reason))
    assert isinstance(moved, WorkflowInstance)  # noqa: S101
    return moved


async def resume_run(
    session: AsyncSession, ctx: OrgContext, instance: WorkflowInstance, reason: str | None
) -> WorkflowInstance:
    """Returns a paused run to the state it was paused in."""
    if instance.state != "paused" or instance.held_from is None:
        raise sm.InvalidTransitionError(instance.state, "resume", "only a paused run resumes")
    moved = await transition(session, ctx, instance, instance.held_from, Evidence(reason=reason))
    assert isinstance(moved, WorkflowInstance)  # noqa: S101
    return moved
