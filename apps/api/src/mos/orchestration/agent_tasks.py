"""Tasks that an agent does (backlog 2.3.7, ORCHESTRATION_DESIGN.md §2-§3).

A task names the agent version that does it (``agent_key``, pinned at ``<id>@<version>`` when
the task is added) and holds the agent's input, validated against that version's input
contract. Workflows pass only the task id; the input stays in Postgres.

Running a task:

1. ``claim`` moves an ``assigned`` task to ``in_progress`` in its own transaction, so people
   see that work started. A task in any other state is left alone (paused, cancelled, done),
   except ``in_progress``, which runs again (a retry, or a person resumed it).
2. ``run`` runs the agent with the context its definition declares and the read-only tool
   catalogue, records the ``agent_execution`` with the task id, and moves the task in the same
   transaction:

   - a validated output goes to ``qa_review`` (a reviewer, never the same agent, decides next);
   - a pause or the emergency stop covering the brand or the agent's department (checked
     first, so no model is called and nothing is charged), an escalation, a used-up spend
     quota, a rejected request, an input that no longer fits, or a model that stayed
     unavailable on the final attempt goes to ``blocked`` with the reason a person needs
     (resuming returns the task to ``in_progress`` to run again);
   - a model that is unavailable before the final attempt leaves the task ``in_progress``, and
     the caller retries later.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agent_context.builder import build as build_context
from mos.agent_context.tools import catalogue
from mos.agent_context.workspace import Viewer
from mos.agents import runtime
from mos.agents.definition import AgentDefinition
from mos.agents.registry import Registry, registry
from mos.agents.runtime import AgentNotRunnableError, Execution, InputContractError
from mos.agents.tools import AgentTool
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.storage import ObjectStore
from mos.governance import service as governance
from mos.knowledge.embeddings import Embedder
from mos.model_gateway.service import Gateway
from mos.planning.models import MonthKit, MonthlyPlan
from mos.plans import credits
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

logger = logging.getLogger(__name__)

QUOTA_USED: Final = "Your organization has used up its AI spending limit for now."
NO_CREDITS: Final = "There are not enough credits left for this work."
REJECTED: Final = "The model provider rejected the request; check the input or the definition."
UNAVAILABLE: Final = "The model stayed unavailable on every attempt; resume to try again."

# Why an agent handed its work to a person, in plain words. The machine-readable codes stay on
# the agent execution (``reason``, ``escalated_to``) and in its audit event.
ESCALATION_WHY: Final[Mapping[str, str]] = {
    "validation_failed": "Its draft did not pass the app's checks",
    "invalid_output": "Its answer was not in a form the app can use",
    "refused": "The AI would not write this one",
    "over_budget": "Finishing it would have cost more than this task is allowed",
    "step_limit": "It ran out of steps before it finished",
}
ESCALATION_WHO: Final[Mapping[str, str]] = {
    "human.marketer": "a marketer on your team",
    "human.approver": "an approver on your team",
    "human.analyst": "an analyst on your team",
    "human.owner": "the business owner",
}


def escalation_text(reason: str | None, target: str | None) -> str:
    """Why a task waits for a person, in words people read: no role ids or reason codes.

    For example: Its draft did not pass the app's checks, so it needs a marketer on your team."""
    why = ESCALATION_WHY.get(reason or "", "The AI could not finish it")
    who = ESCALATION_WHO.get(target or "", "a person on your team")
    return f"{why}, so it needs {who}."


@dataclass(frozen=True)
class AgentServices:
    gateway: Gateway
    embedder: Embedder
    # Object storage, for tools that read stored text (captured pages).
    store: ObjectStore | None = None

    def tools(self, viewer: Viewer | None = None) -> Mapping[str, AgentTool]:
        """``viewer``: the person an assistant turn answers."""
        return catalogue(self.embedder, self.store, viewer)


@dataclass(frozen=True)
class TaskRun:
    task_state: str
    execution: Execution | None = None
    # The model was unavailable and an attempt is left: run again later.
    retry: bool = False


def agents() -> Registry:
    """The agent definitions tasks are resolved in."""
    return registry()


def definition_for(agent_key: str) -> AgentDefinition:
    """``<id>@<version>``, or ``<id>`` for the highest active version."""
    agent_id, _, version = agent_key.partition("@")
    if version and not version.isdigit():
        raise ValueError(f"unknown agent {agent_key!r}")
    found = agents().get(agent_id, int(version) if version else None)
    if found is None:
        raise ValueError(f"unknown agent {agent_key!r}")
    return found


async def add_agent_task(
    session: AsyncSession,
    ctx: OrgContext,
    instance: WorkflowInstance,
    *,
    key: str,
    agent_key: str,
    payload: BaseModel | dict[str, Any],
    depends_on: tuple[UUID, ...] = (),
) -> Task:
    """Adds a task for the agent, pinned to its current version, with a validated input.
    Raises ``InputContractError`` when the input does not fit."""
    definition = definition_for(agent_key)
    data = runtime.validated_input(definition, payload)
    return await workflow.add_task(
        session,
        ctx,
        instance,
        key=key,
        agent_key=definition.ref,
        depends_on=depends_on,
        input=data.model_dump(mode="json"),
        input_contract=definition.input_contract,
    )


async def _locked(session: AsyncSession, task_id: UUID) -> Task:
    task = await session.scalar(select(Task).where(Task.id == task_id).with_for_update())
    if task is None:
        raise not_found("task")
    return task


# Why a task could not start or finish, in words people read (bug t4-1: they read agent ids,
# contract names and raw exception text). The details for developers go to the log.
NOT_SET_UP: Final = "This task is missing what the AI needs to start, so a person needs to do it."
AGENT_GONE: Final = (
    "The AI team member for this task is no longer available, so a person needs to do it."
)
AGENT_CANNOT_START: Final = (
    "The AI team member could not start this task as it is set up, so a person needs to look at it."
)
PROVIDER_REFUSED: Final = (
    "The AI service turned this request down, so a person needs to look at it."
)
MODEL_DOWN: Final = (
    "The AI service did not answer, even after several tries. Ask for it again in a while."
)
# A pause or the emergency stop holds AI work at its next step, wherever it was asked (a
# page, the chat, an event or a schedule: they all run here), before any model call or
# credit (bugs t5-08, t2-03). The same sentences as scheduled work's (scheduled_tasks).
PAUSED: Final[Mapping[str, str]] = {
    "global": "Work is paused on the whole platform",
    "org": "Work is paused for the whole organization",
    "brand": "Work is paused for this brand",
    "department": "Work is paused for this part of the AI team",
}


def paused_text(scope: str) -> str:
    """Why paused work did not run, in words people read."""
    why = PAUSED.get(scope, "Work is paused")
    return f"{why}, so the AI did not do this. Ask again once the pause is released."


# --- paying for a request (bug t5-06) ------------------------------------------------------
# The price list charges a request (a monthly plan, a research report, a weekly review), not
# each agent run in it: a retry the code asks for after the AI's own mistake, or several
# agents working on one "Plan my month", are one charge. A request that ends with nothing to
# use gives it back (``give_back``), as a failed post does (COST_MODEL.md 3b).


NOTHING_CAME: Final = "The request ended with nothing to use, so its credits were given back."


def _uuid(text: str) -> UUID | None:
    try:
        return UUID(text)
    except ValueError:
        return None


async def _kit_of(session: AsyncSession, instance: WorkflowInstance) -> UUID | None:
    """The month kit ("Plan my month") the instance's request is a part of, if any."""
    kind, _, ref = (instance.trigger_ref or "").partition(":")
    found = _uuid(ref)
    if found is None:
        return None
    if kind == "month_kit":
        return found
    if kind == "monthly_plan":
        plan = await session.get(MonthlyPlan, found)
        return None if plan is None else plan.month_kit_id
    if kind == "opportunity_suggestion":
        kit: UUID | None = await session.scalar(
            select(MonthKit.id).where(MonthKit.suggestion_id == found).limit(1)
        )
        return kit
    return None


async def charge_key(session: AsyncSession, instance: WorkflowInstance) -> str:
    """The one credit spend the instance's request pays: its own, or its month kit's."""
    kit = await _kit_of(session, instance)
    return f"request:month_kit:{kit}" if kit is not None else f"request:{instance.id}"


async def give_back(
    session: AsyncSession, ctx: OrgContext, instance: WorkflowInstance | None, reason: str
) -> int:
    """The request ended with nothing to use: what it paid is given back, once. A part of a
    month kit gives nothing back by itself; the kit does when it ends with nothing."""
    if instance is None:
        return 0
    kit = await _kit_of(session, instance)
    if kit is not None and instance.definition_key != "month_kit":
        return 0
    key = await charge_key(session, instance)
    return await credits.refund(session, ctx, key=key, by=instance.definition_key, reason=reason)


async def claim(session: AsyncSession, ctx: OrgContext, task_id: UUID) -> str:
    """The task's state after claiming: ``in_progress`` means run it now."""
    task = await _locked(session, task_id)
    if task.state == "assigned":
        await workflow.transition(session, ctx, task, "in_progress")
    return task.state


async def run(
    session: AsyncSession,
    ctx: OrgContext,
    services: AgentServices,
    task_id: UUID,
    *,
    final_attempt: bool,
) -> TaskRun:
    task = await _locked(session, task_id)
    if task.state != "in_progress":
        return TaskRun(task.state)
    if task.agent_key is None or task.input is None:
        return await _block(session, ctx, task, NOT_SET_UP)
    try:
        definition = definition_for(task.agent_key)
    except ValueError:
        logger.warning("task %s names an unknown agent %s", task.id, task.agent_key)
        return await _block(session, ctx, task, AGENT_GONE)
    if task.input_contract != definition.input_contract:
        logger.warning(
            "task %s carries %s; %s takes %s",
            task.id,
            task.input_contract,
            definition.ref,
            definition.input_contract,
        )
        return await _block(session, ctx, task, AGENT_CANNOT_START)
    scope = await governance.covering_pause(
        session, task.brand_id, definition.department, None, None
    )
    if scope is not None:
        return await _block(session, ctx, task, paused_text(scope))
    instance = await session.get(WorkflowInstance, task.workflow_instance_id)
    try:
        context = await build_context(session, ctx, definition, task.brand_id)
        execution = await runtime.run(
            session,
            ctx,
            services.gateway,
            definition,
            task.input,
            brand_id=task.brand_id,
            task_id=task.id,
            workflow_instance_id=task.workflow_instance_id,
            workflow_key=instance.definition_key if instance is not None else None,
            tools=services.tools(),
            context=context,
            charge_key=None if instance is None else await charge_key(session, instance),
        )
    except (AgentNotRunnableError, InputContractError) as exc:
        logger.warning("task %s: %s cannot run: %s", task.id, definition.ref, exc)
        return await _block(session, ctx, task, AGENT_CANNOT_START)
    except ProblemError as exc:
        if exc.code != "credits_exhausted":
            raise
        return await _block(session, ctx, task, NO_CREDITS)

    if execution.status == "succeeded":
        await workflow.transition(session, ctx, task, "qa_review")
        return TaskRun(task.state, execution)
    if execution.retryable and not final_attempt:
        return TaskRun(task.state, execution, retry=True)
    match execution.status, execution.reason:
        case "escalated", reason:
            why = escalation_text(reason, execution.escalated_to)
        case "blocked", _:
            why = QUOTA_USED
        case "failed", "rejected":
            why = PROVIDER_REFUSED
        case _:
            why = MODEL_DOWN
    await workflow.transition(session, ctx, task, "blocked", workflow.Evidence(reason=why))
    return TaskRun(task.state, execution)


async def _block(session: AsyncSession, ctx: OrgContext, task: Task, why: str) -> TaskRun:
    await workflow.transition(session, ctx, task, "blocked", workflow.Evidence(reason=why))
    return TaskRun(task.state)
