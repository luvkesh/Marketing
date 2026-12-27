"""Budgets: made, changed and retired by people only (backlog 7.1.1).

SECURITY_AND_GOVERNANCE.md §5 gives budget ceilings to the account owner. A change that
loosens a budget (a new budget, a higher limit, hard made soft, protection taken off, a
budget retired) is the owner's (``budget.manage``) with a second factor in the last few
minutes; the routes check both before calling here. Tightening one (a lower limit, made
hard or protected, a new name) is any governance manager's. Agents have no route here at
all: the Action Gateway will only ever reserve against budgets (7.1.2).

Every change is a new version with a ``budget_revision`` row and an audit event; a caller
names the version it read, so two people cannot overwrite each other.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.budget import periods
from mos.budget.models import MAX_LIMIT_MINOR, PERIODS, Budget, BudgetRevision
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found

FOREIGN_KEY_VIOLATION = "23503"


@dataclass(frozen=True)
class BudgetIn:
    name: str
    period: str
    starts_on: date
    limit_minor: int
    currency: str
    time_zone: str
    brand_id: UUID | None = None
    channel: str | None = None
    campaign_id: UUID | None = None
    ends_on: date | None = None
    hard: bool = True
    protected: bool = False
    note: str | None = None


@dataclass(frozen=True)
class BudgetChange:
    version: int
    name: str | None = None
    limit_minor: int | None = None
    hard: bool | None = None
    protected: bool | None = None
    note: str | None = None


@dataclass(frozen=True)
class _State:
    name: str
    limit_minor: int
    hard: bool
    protected: bool
    status: str


def _state(b: Budget) -> _State:
    return _State(b.name, b.limit_minor, b.hard, b.protected, b.status)


def _after(b: Budget, change: BudgetChange) -> _State:
    return _State(
        name=b.name if change.name is None else change.name,
        limit_minor=b.limit_minor if change.limit_minor is None else change.limit_minor,
        hard=b.hard if change.hard is None else change.hard,
        protected=b.protected if change.protected is None else change.protected,
        status=b.status,
    )


def loosens(before: _State, after: _State) -> bool:
    """More money, or fewer rules: the owner's call."""
    return (
        after.limit_minor > before.limit_minor
        or (before.hard and not after.hard)
        or (before.protected and not after.protected)
        or (before.status == "active" and after.status != "active")
    )


def _check(new: BudgetIn) -> None:
    if new.period not in PERIODS:
        raise ProblemError(422, "invalid_budget", f"period must be one of {', '.join(PERIODS)}")
    if new.period == "total" and new.ends_on is None:
        raise ProblemError(422, "invalid_budget", "a total budget needs its last day")
    if new.ends_on is not None and new.ends_on < new.starts_on:
        raise ProblemError(422, "invalid_budget", "the last day is before the first")
    if new.campaign_id is not None and new.brand_id is None:
        raise ProblemError(422, "invalid_budget", "a campaign budget belongs to a brand")
    try:
        periods.check_time_zone(new.time_zone)
    except ValueError as exc:
        raise ProblemError(422, "invalid_budget", str(exc)) from None
    _check_limit(new.limit_minor)


def _check_limit(limit_minor: int) -> None:
    if not 0 < limit_minor <= MAX_LIMIT_MINOR:
        raise ProblemError(
            422,
            "invalid_budget",
            f"the limit is a whole number of minor units, 1 to {MAX_LIMIT_MINOR}",
        )


def _person(ctx: OrgContext) -> UUID:
    """Budgets are set by people: no agent, connector or system actor has a route here."""
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "people_only", "budgets are set by people")
    return ctx.user_id


def _visible(ctx: OrgContext, b: Budget) -> bool:
    return ctx.brand_ids is None or b.brand_id is None or b.brand_id in ctx.brand_ids


def _may_set(ctx: OrgContext, brand_id: UUID | None) -> None:
    """An organization-wide budget binds every brand: people limited to some brands see it
    (it limits their brands too) but neither make, change nor retire one. The same rule and
    answer as ``mos.tenancy.service.whole_organization``, which sits above this module."""
    if brand_id is None and ctx.brand_ids is not None:
        raise ProblemError(
            403,
            "all_brands_required",
            "only people with access to every brand can set a budget for the organization",
        )


async def create(session: AsyncSession, ctx: OrgContext, new: BudgetIn) -> Budget:
    """The caller checked ``budget.manage`` and a recent second factor."""
    who = _person(ctx)
    _check(new)
    _may_set(ctx, new.brand_id)
    if new.brand_id is not None and ctx.brand_ids is not None and new.brand_id not in ctx.brand_ids:
        raise not_found("brand")
    b = Budget(
        organization_id=ctx.org_id,
        brand_id=new.brand_id,
        channel=new.channel,
        campaign_id=new.campaign_id,
        name=new.name,
        period=new.period,
        starts_on=new.starts_on,
        ends_on=new.ends_on,
        time_zone=new.time_zone,
        limit_minor=new.limit_minor,
        currency=new.currency,
        hard=new.hard,
        protected=new.protected,
        status="active",
        version=1,
        created_by=who,
    )
    try:
        async with session.begin_nested():
            session.add(b)
            await session.flush()
    except IntegrityError as exc:
        # The composite keys hold the brand and campaign to this organization (and the
        # campaign to the brand); a key that names nothing here is not found.
        if getattr(exc.orig, "sqlstate", None) == FOREIGN_KEY_VIOLATION:
            raise not_found("campaign" if new.campaign_id else "brand") from None
        raise
    _revision(session, ctx, b, loosened=True, note=new.note)
    await audit.record(session, ctx, "budget.created", "budget", b.id, _shown(b))
    return b


async def change(
    session: AsyncSession,
    ctx: OrgContext,
    budget_id: UUID,
    change: BudgetChange,
    *,
    may_loosen: Callable[[], None],
) -> Budget:
    """``may_loosen`` raises unless the person may loosen budgets (owner, second factor)."""
    _person(ctx)
    if change.limit_minor is not None:
        _check_limit(change.limit_minor)
    b = await _for_update(session, ctx, budget_id, change.version)
    _may_set(ctx, b.brand_id)
    if b.status != "active":
        raise ProblemError(409, "budget_retired", "a retired budget cannot change")
    before, after = _state(b), _after(b, change)
    if after == before:
        return b
    loosened = loosens(before, after)
    if loosened:
        may_loosen()
    b.name, b.limit_minor, b.hard, b.protected = (
        after.name,
        after.limit_minor,
        after.hard,
        after.protected,
    )
    b.version += 1
    b.updated_at = datetime.now(UTC)
    await session.flush()
    _revision(session, ctx, b, loosened=loosened, note=change.note)
    await audit.record(
        session,
        ctx,
        "budget.changed",
        "budget",
        b.id,
        {
            "version": b.version,
            "loosened": loosened,
            "limit_minor": {"from": before.limit_minor, "to": after.limit_minor},
            "currency": b.currency,
            "hard": after.hard,
            "protected": after.protected,
        },
    )
    return b


async def retire(
    session: AsyncSession, ctx: OrgContext, budget_id: UUID, version: int, note: str | None
) -> Budget:
    """The caller checked ``budget.manage`` and a recent second factor: a retired budget
    no longer limits anything."""
    who = _person(ctx)
    b = await _for_update(session, ctx, budget_id, version)
    _may_set(ctx, b.brand_id)
    if b.status == "retired":
        return b
    b.status, b.retired_at, b.retired_by = "retired", datetime.now(UTC), who
    b.version += 1
    b.updated_at = b.retired_at
    await session.flush()
    _revision(session, ctx, b, loosened=True, note=note)
    await audit.record(session, ctx, "budget.retired", "budget", b.id, {"version": b.version})
    return b


async def get(session: AsyncSession, ctx: OrgContext, budget_id: UUID) -> Budget:
    b = await session.get(Budget, budget_id)
    if b is None or not _visible(ctx, b):
        raise not_found("budget")
    return b


async def listed(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    brand_id: UUID | None = None,
    status: str | None = "active",
) -> list[Budget]:
    """The organization's budgets a member can see; with ``brand_id``, those that bind the
    brand (its own and the organization-wide ones)."""
    q = select(Budget)
    if status is not None:
        q = q.where(Budget.status == status)
    if brand_id is not None:
        q = q.where((Budget.brand_id == brand_id) | Budget.brand_id.is_(None))
    if ctx.brand_ids is not None:
        q = q.where(Budget.brand_id.in_(ctx.brand_ids) | Budget.brand_id.is_(None))
    rows = await session.scalars(q.order_by(Budget.created_at, Budget.id))
    return list(rows)


async def revisions(
    session: AsyncSession, ctx: OrgContext, budget_id: UUID
) -> list[BudgetRevision]:
    await get(session, ctx, budget_id)
    rows = await session.scalars(
        select(BudgetRevision)
        .where(BudgetRevision.budget_id == budget_id)
        .order_by(BudgetRevision.version)
    )
    return list(rows)


async def _for_update(
    session: AsyncSession, ctx: OrgContext, budget_id: UUID, version: int
) -> Budget:
    b = await session.scalar(select(Budget).where(Budget.id == budget_id).with_for_update())
    if b is None or not _visible(ctx, b):
        raise not_found("budget")
    if b.version != version:
        raise ProblemError(
            409,
            "version_conflict",
            "the budget changed since it was read; reload it",
            {"version": b.version},
        )
    return b


def _revision(
    session: AsyncSession, ctx: OrgContext, b: Budget, *, loosened: bool, note: str | None
) -> None:
    session.add(
        BudgetRevision(
            organization_id=ctx.org_id,
            budget_id=b.id,
            version=b.version,
            name=b.name,
            limit_minor=b.limit_minor,
            hard=b.hard,
            protected=b.protected,
            status=b.status,
            loosened=loosened,
            note=note,
            changed_by=_person(ctx),
        )
    )


def _shown(b: Budget) -> dict[str, Any]:
    return {
        "name": b.name,
        "brand_id": str(b.brand_id) if b.brand_id else None,
        "channel": b.channel,
        "campaign_id": str(b.campaign_id) if b.campaign_id else None,
        "period": b.period,
        "starts_on": b.starts_on.isoformat(),
        "ends_on": b.ends_on.isoformat() if b.ends_on else None,
        "time_zone": b.time_zone,
        "limit_minor": b.limit_minor,
        "currency": b.currency,
        "hard": b.hard,
        "protected": b.protected,
    }
