"""AI agents' changes to calendar entries (backlog 3.5.3; AUTONOMY_POLICY.md §3 and §8).

An agent never edits the calendar itself. A workflow running the agent calls ``propose`` with
the agent execution as the actor; the change is checked against the calendar's rules, then
the Action Gateway decides it as ``calendar.revise_future``:

- allowed: applied at once, and the revision names the agent execution and the proposal.
  The gateway allows it only when the entry is more than 48 hours ahead before and after
  the change (the routine rule, checked here in code) at a level that lets the agent act.
- needs approval, or L1 advisory: kept as a pending proposal on the entry. A person who
  can edit the calendar accepts it (the revision names that person and the proposal) or
  rejects it. Calendar proposals do not open generic approvals.
- any other denial (a pause, no delegation, a policy rule): kept as refused, with the
  gateway's reasons; nobody can accept it.

So nothing within 48 hours changes without a person.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.models import AgentExecution
from mos.agents.registry import Registry
from mos.agents.registry import registry as agent_registry
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.governance import service as governance
from mos.governance.gateway import Requester
from mos.governance.models import ActionRequest
from mos.planning import calendar
from mos.planning.models import CalendarChangeProposal, CalendarEntry

ACTION_TYPE = "calendar.revise_future"
ROUTINE_AHEAD = timedelta(hours=48)
_IDS = frozenset({"objective_id", "campaign_id", "audience_segment_id", "opportunity_id"})


def encode(changes: dict[str, Any]) -> dict[str, Any]:
    """Field changes as JSON: ids and times as strings."""
    out: dict[str, Any] = {}
    for key, value in changes.items():
        if isinstance(value, UUID):
            value = str(value)
        elif isinstance(value, datetime):
            value = value.replace(tzinfo=None).isoformat()
        out[key] = value
    return out


def decode(stored: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in stored.items():
        if key in _IDS and value is not None:
            value = UUID(value)
        elif key == "planned_local":
            value = datetime.fromisoformat(value)
        out[key] = value
    return out


def routine(before: datetime, after: datetime, now: datetime) -> bool:
    """AUTONOMY_POLICY.md §3: the entry is more than 48 hours ahead, before and after."""
    return min(before, after) > now + ROUTINE_AHEAD


def _agent_of(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "agent" or ctx.actor_id is None:
        raise ProblemError(403, "agent_required", "only an agent run proposes calendar changes")
    return ctx.actor_id


async def propose(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    entry_id: UUID,
    *,
    version: int,
    reason: str,
    changes: dict[str, Any] | None = None,
    target: str | None = None,
    agents: Registry | None = None,
    now: datetime | None = None,
) -> CalendarChangeProposal:
    """An agent's edit (``changes``, as for ``calendar.update``) or status move (``target``)
    on the entry version it saw. Returns the proposal; its status says what happened."""
    execution_id = _agent_of(ctx)
    why = reason.strip()
    if not why:
        raise ProblemError(422, "reason_required", "say why the entry changes")
    if (changes is None) == (target is None):
        raise ProblemError(422, "validation_failed", "propose either field changes or a status")
    execution = await session.get(AgentExecution, execution_id)
    if execution is None or execution.brand_id not in (None, brand_id):
        raise not_found("agent execution")
    agents = agents or agent_registry()
    ref = f"{execution.agent_id}@{execution.agent_version}"
    definition = agents.by_ref(ref)
    if definition is None:
        raise ProblemError(409, "agent_unknown", f"{ref} is not in the agent registry")

    entry = await calendar.locked(session, brand_id, entry_id, version)
    if changes is not None:
        values = await calendar.plan_edit(session, brand_id, entry, changes)
        if not calendar.changes_anything(entry, values):
            raise ProblemError(422, "nothing_changes", "the proposal changes nothing")
        after = values.get("planned_at", entry.planned_at)
        payload: dict[str, Any] = {"changes": encode(changes)}
    else:
        assert target is not None  # noqa: S101 (checked above)
        calendar.check_move(entry, target, why)
        after = entry.planned_at
        payload = {"status": target}
    payload |= {"entry_id": str(entry.id), "base_version": version, "reason": why}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:32]
    target_ref = {"calendar_entry_id": str(entry.id)}
    if entry.campaign_id is not None:
        target_ref["campaign_id"] = str(entry.campaign_id)

    submitted = await governance.submit(
        session,
        ctx,
        governance.ActionRequestIn(
            brand_id=brand_id,
            action_type=ACTION_TYPE,
            department=definition.department,
            idempotency_key=f"calendar:{execution.id}:{digest}",
            payload=payload,
            channel=entry.channel,
            target_ref=target_ref,
        ),
        Requester("agent", ref),
        delegations=agents,
        routine=routine(entry.planned_at, after, now or datetime.now(UTC)),
        open_approval=False,
    )
    request = submitted.request
    if submitted.replayed:
        existing = await session.scalar(
            select(CalendarChangeProposal).where(
                CalendarChangeProposal.action_request_id == request.id
            )
        )
        if existing is None:
            raise ProblemError(409, "idempotency_conflict", "this request is not a proposal")
        return existing

    if request.decision == "allow":
        status = "applied"
    elif request.decision == "needs_approval" or request.reasons[-1]["code"] == "advisory_only":
        status = "pending"
    else:
        status = "refused"
    proposal = CalendarChangeProposal(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        entry_id=entry.id,
        base_version=version,
        kind="edit" if changes is not None else "status",
        changes=payload.get("changes"),
        target_status=target,
        reason=why,
        agent_execution_id=execution.id,
        agent_ref=ref,
        action_request_id=request.id,
        status=status,
    )
    session.add(proposal)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "calendar.proposal_created",
        "calendar_change_proposal",
        proposal.id,
        {
            "brand_id": str(brand_id),
            "entry_id": str(entry.id),
            "status": status,
            "decision": request.decision,
            "codes": [r["code"] for r in request.reasons],
        },
    )
    if status == "applied":
        await _apply(session, ctx, proposal)
    return proposal


async def _apply(session: AsyncSession, ctx: OrgContext, proposal: CalendarChangeProposal) -> None:
    if proposal.kind == "edit":
        assert proposal.changes is not None  # noqa: S101 (database check)
        await calendar.update(
            session,
            ctx,
            proposal.brand_id,
            proposal.entry_id,
            version=proposal.base_version,
            changes=decode(proposal.changes),
            reason=proposal.reason,
            proposal_id=proposal.id,
        )
    else:
        assert proposal.target_status is not None  # noqa: S101 (database check)
        await calendar.move(
            session,
            ctx,
            proposal.brand_id,
            proposal.entry_id,
            version=proposal.base_version,
            target=proposal.target_status,
            reason=proposal.reason,
            proposal_id=proposal.id,
        )


async def _pending(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, proposal_id: UUID
) -> CalendarChangeProposal:
    if ctx.actor_type != "user" or (ctx.user_id or ctx.actor_id) is None:
        raise ProblemError(403, "person_required", "a person decides on an agent's proposal")
    proposal = await session.get(CalendarChangeProposal, proposal_id, with_for_update=True)
    if proposal is None or proposal.brand_id != brand_id:
        raise not_found("proposal")
    if proposal.status != "pending":
        raise ProblemError(409, f"proposal_{proposal.status}", f"the proposal is {proposal.status}")
    return proposal


async def _decide(
    session: AsyncSession,
    ctx: OrgContext,
    proposal: CalendarChangeProposal,
    status: str,
    note: str | None,
) -> None:
    proposal.status = status
    proposal.decided_by = ctx.user_id or ctx.actor_id
    proposal.decided_at = datetime.now(UTC)
    proposal.note = note.strip() if note and note.strip() else None
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"calendar.proposal_{status}",
        "calendar_change_proposal",
        proposal.id,
        {"brand_id": str(proposal.brand_id), "entry_id": str(proposal.entry_id)},
    )


async def accept(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    proposal_id: UUID,
    *,
    note: str | None = None,
) -> CalendarChangeProposal:
    """A person carries out the agent's change; the revision names them and the proposal.
    Only while the entry is still the version the agent saw."""
    proposal = await _pending(session, ctx, brand_id, proposal_id)
    entry = await calendar.get(session, brand_id, proposal.entry_id)
    if entry.version != proposal.base_version:
        raise ProblemError(
            409,
            "proposal_outdated",
            "the entry changed after the agent proposed this; reject it",
            {"version": entry.version, "base_version": proposal.base_version},
        )
    await _apply(session, ctx, proposal)
    await _decide(session, ctx, proposal, "accepted", note)
    return proposal


async def reject(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    proposal_id: UUID,
    *,
    note: str | None = None,
) -> CalendarChangeProposal:
    proposal = await _pending(session, ctx, brand_id, proposal_id)
    await _decide(session, ctx, proposal, "rejected", note)
    return proposal


@dataclass(frozen=True)
class Listed:
    proposal: CalendarChangeProposal
    request: ActionRequest
    entry: CalendarEntry

    @property
    def outdated(self) -> bool:
        """Pending, but the entry changed since: it can only be rejected."""
        return (
            self.proposal.status == "pending" and self.entry.version != self.proposal.base_version
        )


async def proposals(
    session: AsyncSession,
    brand_id: UUID,
    *,
    entry_id: UUID | None = None,
    statuses: Sequence[str] = (),
    proposal_id: UUID | None = None,
) -> list[Listed]:
    """Newest first."""
    query = (
        select(CalendarChangeProposal, ActionRequest, CalendarEntry)
        .join(ActionRequest, ActionRequest.id == CalendarChangeProposal.action_request_id)
        .join(CalendarEntry, CalendarEntry.id == CalendarChangeProposal.entry_id)
        .where(CalendarChangeProposal.brand_id == brand_id)
        .order_by(CalendarChangeProposal.created_at.desc(), CalendarChangeProposal.id.desc())
    )
    if entry_id is not None:
        query = query.where(CalendarChangeProposal.entry_id == entry_id)
    if statuses:
        query = query.where(CalendarChangeProposal.status.in_(statuses))
    if proposal_id is not None:
        query = query.where(CalendarChangeProposal.id == proposal_id)
    rows = await session.execute(query)
    return [Listed(p, r, e) for p, r, e in rows]


async def one(session: AsyncSession, brand_id: UUID, proposal_id: UUID) -> Listed:
    found = await proposals(session, brand_id, proposal_id=proposal_id)
    if not found:
        raise not_found("proposal")
    return found[0]
