"""Reservations against budgets: the Action Gateway's budget step (backlog 7.1.2).

``check`` finds every active budget that encloses a spend (same currency, the
organization's or the request's brand, no channel or the request's, no campaign or the
request's, sharing a day with it), locks them in id order (``SELECT … FOR UPDATE``, so two
requests over the same budget wait for each other and never deadlock), and for each window
the spend touches compares what is already held and committed there, plus the most the
spend could cost there, with the limit. ``hold`` then writes one reservation per budget
and window in the same transaction, before the locks are let go, so

    Σ committed + Σ held + new ≤ limit

holds for every hard budget at every moment (P7 exit 1). A soft budget may be passed only
with an approval. A spend that no budget in its currency encloses is refused: an
organization's budgets limit only spends in their own currency (OD-18).

Reservations count while held and not past ``expires_at``, and once committed. They are
committed when the action is executed, released when it fails, is rejected or its approval
expires.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.budget import periods
from mos.budget.exposure import Exposure
from mos.budget.models import Budget, BudgetReservation
from mos.core.db import OrgContext

RELEASE_REASONS = ("failed", "rejected", "expired")


@dataclass(frozen=True)
class Hold:
    budget_id: UUID
    window: periods.Window
    amount_minor: int
    over_soft: bool


@dataclass(frozen=True)
class Refusal:
    code: str  # no_budget | budget_exceeded
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Plan:
    """What ``check`` found: holds to write, or why the spend is refused."""

    currency: str
    holds: tuple[Hold, ...] = ()
    refusal: Refusal | None = None
    # Soft budgets the spend would pass: it may be held only with an approval.
    over_soft: tuple[UUID, ...] = ()


def counting(now: datetime) -> Any:
    """Reservations that use up their budget's window now."""
    return or_(
        BudgetReservation.status == "committed",
        (BudgetReservation.status == "held") & (BudgetReservation.expires_at > now),
    )


async def enclosing(
    session: AsyncSession,
    *,
    brand_id: UUID,
    channel: str | None,
    campaign_id: UUID | None,
    exposure: Exposure,
    lock: bool,
) -> list[Budget]:
    q = (
        select(Budget)
        .where(
            Budget.status == "active",
            Budget.currency == exposure.currency,
            or_(Budget.brand_id.is_(None), Budget.brand_id == brand_id),
            or_(Budget.channel.is_(None), Budget.channel == channel),
            or_(Budget.campaign_id.is_(None), Budget.campaign_id == campaign_id),
        )
        .order_by(Budget.id)
    )
    rows = list(await session.scalars(q.with_for_update() if lock else q))
    return [b for b in rows if _windows(b, exposure)]


def _windows(b: Budget, exposure: Exposure) -> list[tuple[periods.Window, int]]:
    """The budget's windows the spend may cost something in, with the most it may cost."""
    slack = timedelta(days=1 if b.time_zone != exposure.time_zone else 0)
    start = exposure.first_day - slack
    end = exposure.last_day + timedelta(days=1) + slack
    out = []
    for w in periods.overlapping(b.period, b.starts_on, b.ends_on, start, end):
        most = exposure.most_in(w, b.time_zone)
        if most > 0:
            out.append((w, most))
    return out


async def used(
    session: AsyncSession, budget_id: UUID, window: periods.Window, now: datetime
) -> int:
    total = await session.scalar(
        select(func.coalesce(func.sum(BudgetReservation.amount_minor), 0)).where(
            BudgetReservation.budget_id == budget_id,
            BudgetReservation.window_start == window.start,
            counting(now),
        )
    )
    return int(total or 0)


async def check(
    session: AsyncSession,
    *,
    brand_id: UUID,
    channel: str | None,
    campaign_id: UUID | None,
    exposure: Exposure,
    now: datetime | None = None,
) -> Plan:
    """Lock the enclosing budgets and decide. The locks last until the transaction ends."""
    now = now or datetime.now(UTC)
    budgets = await enclosing(
        session,
        brand_id=brand_id,
        channel=channel,
        campaign_id=campaign_id,
        exposure=exposure,
        lock=True,
    )
    if not budgets:
        return Plan(
            exposure.currency,
            refusal=Refusal(
                "no_budget",
                f"no active {exposure.currency} budget covers this spend",
                {"currency": exposure.currency},
            ),
        )
    holds: list[Hold] = []
    over_soft: list[UUID] = []
    for b in budgets:
        for window, most in _windows(b, exposure):
            already = await used(session, b.id, window, now)
            over = already + most > b.limit_minor
            if over and b.hard:
                return Plan(
                    exposure.currency,
                    refusal=Refusal(
                        "budget_exceeded",
                        f"budget {b.name!r} has {max(b.limit_minor - already, 0)} of "
                        f"{b.limit_minor} {b.currency} (minor units) left from "
                        f"{window.start} to {window.end}; this could spend {most}",
                        {
                            "budget_id": str(b.id),
                            "window_start": window.start.isoformat(),
                            "window_end": window.end.isoformat(),
                            "limit_minor": b.limit_minor,
                            "used_minor": already,
                            "needed_minor": most,
                            "currency": b.currency,
                        },
                    ),
                )
            if over:
                over_soft.append(b.id)
            holds.append(Hold(b.id, window, most, over))
    return Plan(exposure.currency, tuple(holds), over_soft=tuple(dict.fromkeys(over_soft)))


async def hold(
    session: AsyncSession,
    ctx: OrgContext,
    action_request_id: UUID,
    plan: Plan,
    expires_at: datetime,
) -> list[BudgetReservation]:
    rows = [
        BudgetReservation(
            organization_id=ctx.org_id,
            budget_id=h.budget_id,
            action_request_id=action_request_id,
            window_start=h.window.start,
            window_end=h.window.end,
            amount_minor=h.amount_minor,
            currency=plan.currency,
            status="held",
            over_soft=h.over_soft,
            expires_at=expires_at,
        )
        for h in plan.holds
    ]
    session.add_all(rows)
    await session.flush()
    return rows


async def of_request(session: AsyncSession, action_request_id: UUID) -> list[BudgetReservation]:
    rows = await session.scalars(
        select(BudgetReservation)
        .where(BudgetReservation.action_request_id == action_request_id)
        .order_by(BudgetReservation.budget_id, BudgetReservation.window_start)
    )
    return list(rows)


async def commit(
    session: AsyncSession, action_request_id: UUID, now: datetime | None = None
) -> bool:
    """At execution: the holds become committed. False when there is nothing live to commit
    (no hold, or every hold expired or was released), so the action must not run."""
    now = now or datetime.now(UTC)
    rows = await session.scalars(
        select(BudgetReservation)
        .where(BudgetReservation.action_request_id == action_request_id)
        .with_for_update()
    )
    found: Sequence[BudgetReservation] = list(rows)
    if not found:
        return False
    if all(r.status == "committed" for r in found):
        return True  # a later batch of the same action
    if any(r.status == "released" or (r.status == "held" and r.expires_at <= now) for r in found):
        return False
    for r in found:
        if r.status == "held":
            r.status, r.committed_at = "committed", now
    await session.flush()
    return True


async def release(
    session: AsyncSession, action_request_id: UUID, reason: str, now: datetime | None = None
) -> int:
    """Free what the request holds or committed (it failed, was rejected or expired)."""
    if reason not in RELEASE_REASONS:
        raise ValueError(f"unknown release reason {reason!r}")
    result = await session.execute(
        update(BudgetReservation)
        .where(
            BudgetReservation.action_request_id == action_request_id,
            BudgetReservation.status != "released",
        )
        .values(status="released", released_at=now or datetime.now(UTC), release_reason=reason)
    )
    return int(getattr(result, "rowcount", 0) or 0)
