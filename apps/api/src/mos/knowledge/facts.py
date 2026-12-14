"""Verified business facts: versioned, human-confirmed (backlog 1.5.5, PRD §3.5)."""

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.knowledge.models import VerifiedBusinessFact as Fact

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_.]{1,99}$")


def check_key(key: str) -> None:
    if not KEY_PATTERN.fullmatch(key):
        raise ProblemError(
            422, "invalid_fact_key", "fact keys are lower_snake_case, 2-100 chars", {"key": key}
        )


def _require_human(ctx: OrgContext) -> None:
    if ctx.actor_type != "user":
        raise ProblemError(
            403, "human_confirmation_required", "only a person can confirm business facts"
        )


async def _lock_brand(session: AsyncSession, brand_id: UUID) -> None:
    found = (
        await session.execute(
            text("SELECT id FROM brand WHERE id = :b FOR UPDATE"), {"b": brand_id}
        )
    ).first()
    if found is None:
        raise not_found("brand")


async def _next_version(session: AsyncSession, brand_id: UUID, key: str) -> int:
    current = await session.scalar(
        select(func.max(Fact.version)).where(Fact.brand_id == brand_id, Fact.key == key)
    )
    return (current or 0) + 1


async def current_fact(session: AsyncSession, brand_id: UUID, key: str) -> Fact | None:
    return await session.scalar(
        select(Fact).where(Fact.brand_id == brand_id, Fact.key == key, Fact.is_current)
    )


async def _retire_current(session: AsyncSession, brand_id: UUID, key: str) -> None:
    await session.execute(
        update(Fact)
        .where(Fact.brand_id == brand_id, Fact.key == key, Fact.is_current)
        .values(is_current=False)
    )


async def confirm(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    key: str,
    value: Any,
    source_ref: str | None,
) -> Fact:
    """A person states the fact directly. Identical value and source is a no-op."""
    check_key(key)
    _require_human(ctx)
    await _lock_brand(session, brand_id)
    existing = await current_fact(session, brand_id, key)
    if existing is not None and existing.value == value and existing.source_ref == source_ref:
        return existing
    await _retire_current(session, brand_id, key)
    now = datetime.now(UTC)
    row = Fact(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        key=key,
        version=await _next_version(session, brand_id, key),
        status="confirmed",
        is_current=True,
        value=value,
        source_ref=source_ref,
        rationale=None,
        created_by_type=ctx.actor_type,
        created_by_id=ctx.actor_id,
        created_at=now,
        confirmed_by=ctx.actor_id,
        confirmed_at=now,
        decided_by=ctx.actor_id,
        decided_at=now,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "fact.confirmed",
        "verified_business_fact",
        row.id,
        {"brand_id": str(brand_id), "key": key, "version": row.version},
    )
    return row


async def propose(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    key: str,
    value: Any,
    *,
    source_ref: str | None,
    rationale: str,
) -> Fact:
    """Agents (P2+) and people may propose. A proposal is never used as a fact."""
    check_key(key)
    await _lock_brand(session, brand_id)
    row = Fact(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        key=key,
        version=await _next_version(session, brand_id, key),
        status="proposed",
        is_current=False,
        value=value,
        source_ref=source_ref,
        rationale=rationale,
        created_by_type=ctx.actor_type,
        created_by_id=ctx.actor_id,
        created_at=datetime.now(UTC),
        confirmed_by=None,
        confirmed_at=None,
        decided_by=None,
        decided_at=None,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "fact.proposed",
        "verified_business_fact",
        row.id,
        {"brand_id": str(brand_id), "key": key, "version": row.version},
    )
    return row


async def decide(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, proposal_id: UUID, *, accept: bool
) -> Fact:
    _require_human(ctx)
    await _lock_brand(session, brand_id)
    row = await session.get(Fact, proposal_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("proposal")
    if row.status != "proposed":
        raise ProblemError(409, "already_decided", f"proposal is {row.status}")
    now = datetime.now(UTC)
    if accept:
        await _retire_current(session, brand_id, row.key)
        row.status, row.is_current = "confirmed", True
        row.confirmed_by, row.confirmed_at = ctx.actor_id, now
    else:
        row.status = "rejected"
    row.decided_by, row.decided_at = ctx.actor_id, now
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"fact.proposal_{'accepted' if accept else 'rejected'}",
        "verified_business_fact",
        row.id,
        {"key": row.key, "version": row.version},
    )
    return row


async def retract(session: AsyncSession, ctx: OrgContext, brand_id: UUID, key: str) -> Fact:
    """The fact stops being true. History keeps the retracted version."""
    check_key(key)
    _require_human(ctx)
    await _lock_brand(session, brand_id)
    row = await current_fact(session, brand_id, key)
    if row is None:
        raise not_found("fact")
    row.is_current, row.status = False, "retracted"
    row.decided_by, row.decided_at = ctx.actor_id, datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "fact.retracted",
        "verified_business_fact",
        row.id,
        {"key": key, "version": row.version},
    )
    return row


async def overview(session: AsyncSession, brand_id: UUID) -> tuple[list[Fact], list[Fact]]:
    confirmed = await session.scalars(
        select(Fact).where(Fact.brand_id == brand_id, Fact.is_current).order_by(Fact.key)
    )
    pending = await session.scalars(
        select(Fact)
        .where(Fact.brand_id == brand_id, Fact.status == "proposed")
        .order_by(Fact.created_at)
    )
    return list(confirmed), list(pending)


async def history(session: AsyncSession, brand_id: UUID, key: str) -> list[Fact]:
    check_key(key)
    rows = await session.scalars(
        select(Fact).where(Fact.brand_id == brand_id, Fact.key == key).order_by(Fact.version.desc())
    )
    return list(rows)
