"""Write and verify the per-organization audit chain.

Each event stores the hash of the previous event in the same organization. Appends
take a transaction-scoped advisory lock per organization so sequence numbers and
links stay linear under concurrency. The application role has no UPDATE/DELETE grant
on ``audit_event``.
"""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext
from mos.core.ids import uuid7

GENESIS = "0" * 64


def _digest(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _payload(event: AuditEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "organization_id": str(event.organization_id),
        "seq": event.seq,
        "occurred_at": event.occurred_at.isoformat(),
        "actor_type": event.actor_type,
        "actor_id": str(event.actor_id) if event.actor_id else None,
        "action": event.action,
        "entity_type": event.entity_type,
        "entity_id": str(event.entity_id) if event.entity_id else None,
        "data": event.data,
        "prev_hash": event.prev_hash,
    }


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    action: str,
    entity_type: str,
    entity_id: UUID | None,
    data: dict[str, Any] | None = None,
    trace_id: str | None = None,
) -> AuditEvent:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"audit:{ctx.org_id}"},
    )
    last = (
        await session.execute(
            select(AuditEvent.seq, AuditEvent.hash)
            .where(AuditEvent.organization_id == ctx.org_id)
            .order_by(AuditEvent.seq.desc())
            .limit(1)
        )
    ).first()
    event = AuditEvent(
        id=uuid7(),
        organization_id=ctx.org_id,
        seq=(last.seq + 1) if last else 1,
        # Python-side timestamp so the hash covers exactly what is stored.
        occurred_at=datetime.now(UTC),
        actor_type=ctx.actor_type,
        actor_id=ctx.actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        data=data or {},
        trace_id=trace_id,
        prev_hash=last.hash if last else GENESIS,
    )
    event.hash = _digest(_payload(event))
    session.add(event)
    await session.flush()
    return event


async def people_who(
    session: AsyncSession, entity_type: str, entity_id: UUID, actions: Iterable[str]
) -> set[UUID]:
    """The people (users, not agents or the app) recorded doing any of ``actions`` to one
    entity: who wrote or sent it, for a rule that the writer is not its reviewer. Read in the
    caller's tenant session, so only its own organization's log is seen."""
    rows = await session.scalars(
        select(AuditEvent.actor_id).where(
            AuditEvent.entity_type == entity_type,
            AuditEvent.entity_id == entity_id,
            AuditEvent.action.in_(list(actions)),
            AuditEvent.actor_type == "user",
            AuditEvent.actor_id.is_not(None),
        )
    )
    return {r for r in rows if r is not None}


async def people_who_each(
    session: AsyncSession, entity_type: str, entity_ids: Iterable[UUID], actions: Iterable[str]
) -> dict[UUID, set[UUID]]:
    """``people_who`` for many entities of one type in one read: each entity's people (an
    entity nobody did ``actions`` to is left out)."""
    ids = list(entity_ids)
    out: dict[UUID, set[UUID]] = {}
    if not ids:
        return out
    rows = await session.execute(
        select(AuditEvent.entity_id, AuditEvent.actor_id).where(
            AuditEvent.entity_type == entity_type,
            AuditEvent.entity_id.in_(ids),
            AuditEvent.action.in_(list(actions)),
            AuditEvent.actor_type == "user",
            AuditEvent.actor_id.is_not(None),
        )
    )
    for entity_id, actor_id in rows:
        if entity_id is not None and actor_id is not None:
            out.setdefault(entity_id, set()).add(actor_id)
    return out


def visible_to(ctx: OrgContext) -> list[ColumnElement[bool]]:
    """What narrows a read of the log to this reader. Someone with every brand reads it all.
    Someone limited to some brands reads only entries that name one of them: the entry is
    about the brand itself, or its data carries ``brand_id``. Entries that name no brand
    (members, roles, organization settings, and brand work recorded without its brand) are
    not shown to them: leaving out is the safe side, another brand's work is never shown."""
    if ctx.brand_ids is None:
        return []
    brands = sorted(ctx.brand_ids)
    return [
        or_(
            and_(AuditEvent.entity_type == "brand", AuditEvent.entity_id.in_(brands)),
            AuditEvent.data["brand_id"].astext.in_([str(b) for b in brands]),
        )
    ]


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    events_checked: int
    first_broken_seq: int | None = None


async def verify_chain(session: AsyncSession, org_id: UUID) -> ChainReport:
    rows = (
        await session.scalars(
            select(AuditEvent).where(AuditEvent.organization_id == org_id).order_by(AuditEvent.seq)
        )
    ).all()
    prev = GENESIS
    for expected_seq, event in enumerate(rows, start=1):
        if event.seq != expected_seq or event.prev_hash != prev:
            return ChainReport(False, expected_seq - 1, event.seq)
        if _digest(_payload(event)) != event.hash:
            return ChainReport(False, expected_seq - 1, event.seq)
        prev = event.hash
    return ChainReport(True, len(rows))


@dataclass(frozen=True)
class OrgChain:
    org_id: UUID
    report: ChainReport


async def verify_all(session: AsyncSession) -> list[OrgChain]:
    """Every organization's chain, for the scheduled check (backlog 1.2.6). Run it as the
    ``mos_auditor`` role, which reads every organization's events; under the app role, RLS
    would show none."""
    org_ids = (await session.scalars(text("SELECT id FROM organization ORDER BY id"))).all()
    return [OrgChain(org_id, await verify_chain(session, org_id)) for org_id in org_ids]
