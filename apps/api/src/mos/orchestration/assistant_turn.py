"""The assistant turn's steps (``AssistantTurn`` in workflows.py): one person's message
answered by ``d0.assistant``.

``run`` (agents pool, one transaction): finds the pending reply, reads the person's current
membership (their role and permissions now, not when they wrote), builds the agent's input
from the conversation and the catalogues their role allows, runs the agent with the
read-only tools bound to them, and records the outcome on the reply:

- a valid reply is answered, with only the page and the proposals that pass the catalogues
  for this person (``mos.assistant.api.answer``);
- a reply with a number no tool showed is held: the person sees our sentence, never the
  model's text, with the page and the requests that pass the same checks (``hold``);
- anything else fails with a plain reason: the assistant is not switched on (no active
  version, it needs a passing evaluation first), the person left the organization or lost
  the brand, the spend quota is used up, the model stayed unavailable, or no usable answer.

While the model is unavailable and an attempt is left, the reply stays pending and the
activity asks to be retried. ``fail`` ends a turn whose workflow failed. Both are
idempotent: a reply that is no longer pending is left as it is.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agent_context.workspace import Viewer
from mos.agents import runtime
from mos.agents.contracts import AssistantReply
from mos.agents.runtime import AgentNotRunnableError, InputContractError
from mos.assistant import api as assistant
from mos.assistant.models import AssistantMessage
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.iam import service as iam
from mos.orchestration import agent_tasks
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.types import AssistantTurnStep
from mos.tenancy.models import Brand

WORKFLOW_KEY: Final = "assistant_turn"


async def _status(session: AsyncSession, message_id: UUID) -> AssistantTurnStep:
    row = await session.scalar(select(AssistantMessage).where(AssistantMessage.id == message_id))
    if row is None:
        return AssistantTurnStep(status="missing")
    return AssistantTurnStep(status=row.status, reason=row.reason)


def _step(row: AssistantMessage, *, retry: bool = False) -> AssistantTurnStep:
    return AssistantTurnStep(status=row.status, reason=row.reason, retry=retry)


async def run(
    session: AsyncSession,
    ctx: OrgContext,
    services: AgentServices,
    message_id: UUID,
    *,
    final_attempt: bool,
    now: datetime,
) -> AssistantTurnStep:
    turn = await assistant.pending_turn(session, message_id)
    if turn is None:
        return await _status(session, message_id)
    conversation = turn.conversation
    try:
        person = await iam.context_for(session, ctx.org_id, conversation.user_id)
    except ProblemError:
        return _step(await assistant.fail(session, ctx, turn, "not_a_member", now=now))
    if person.brand_ids is not None and conversation.brand_id not in person.brand_ids:
        return _step(await assistant.fail(session, ctx, turn, "no_brand_access", now=now))
    try:
        definition = agent_tasks.definition_for(assistant.AGENT)
    except ValueError:
        return _step(await assistant.fail(session, ctx, turn, "assistant_off", now=now))
    brand = await session.get(Brand, conversation.brand_id)
    if brand is None:
        return _step(await assistant.fail(session, ctx, turn, "no_brand_access", now=now))
    role = person.role or "viewer"
    payload = assistant.turn_request(
        turn,
        role=role,
        permissions=person.permissions,
        brand_name=brand.name,
        today=now.date(),
        version=definition.version,
        screen=definition.input_contract == assistant.SCREEN_CONTRACT,
    )
    viewer = Viewer(conversation.user_id, person.role, person.permissions)
    try:
        execution = await runtime.run(
            session,
            ctx,
            services.gateway,
            definition,
            payload,
            brand_id=conversation.brand_id,
            workflow_key=WORKFLOW_KEY,
            tools=services.tools(viewer),
        )
    except (AgentNotRunnableError, InputContractError):
        return _step(await assistant.fail(session, ctx, turn, "turn_failed", now=now))
    except ProblemError as exc:
        if exc.code != "credits_exhausted":
            raise
        return _step(await assistant.fail(session, ctx, turn, "credits_exhausted", now=now))
    if execution.status == "succeeded" and isinstance(execution.output, AssistantReply):
        read = frozenset(ref for entry in execution.tool_log for ref in entry.get("refs", ()))
        row = await assistant.answer(
            session,
            ctx,
            turn,
            execution_id=execution.id,
            reply=execution.output,
            permissions=person.permissions,
            read=read,
            flags=assistant.flagged(execution.issues),
            now=now,
        )
        return _step(row)
    unchecked = [i for i in execution.issues if i.code == assistant.HELD_NUMBER]
    if execution.status == "escalated" and execution.reason == "validation_failed" and unchecked:
        output = execution.output
        row = await assistant.hold(
            session,
            ctx,
            turn,
            execution_id=execution.id,
            numbers=len(unchecked),
            now=now,
            reply=output if isinstance(output, AssistantReply) else None,
            permissions=person.permissions,
            read=frozenset(ref for entry in execution.tool_log for ref in entry.get("refs", ())),
            flags=assistant.flagged(execution.issues),
        )
        return _step(row)
    if execution.retryable and not final_attempt:
        return _step(turn.reply, retry=True)
    match execution.status, execution.reason:
        case "blocked", _:
            reason = "quota_used"
        case "failed", _:
            reason = "model_unavailable"
        case _:
            reason = "no_answer"
    row = await assistant.fail(session, ctx, turn, reason, execution_id=execution.id, now=now)
    return _step(row)


async def fail(
    session: AsyncSession, ctx: OrgContext, message_id: UUID, reason: str, *, now: datetime
) -> AssistantTurnStep:
    """The workflow itself failed: the person sees it and may write again."""
    turn = await assistant.pending_turn(session, message_id)
    if turn is None:
        return await _status(session, message_id)
    return _step(await assistant.fail(session, ctx, turn, reason, now=now))
