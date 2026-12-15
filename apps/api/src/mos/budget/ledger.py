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

Spend the platforms report (``spend_record``, 7.1.3) counts too: ``use`` takes, for each ad
campaign, the larger of what its reservations hold in the window and what it spent there,
and all of what campaigns without a reservation in the budget spent. A campaign spending
within what was reserved changes nothing; one made on the platform, or spending past its
reservation, uses the budget up as it spends.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.budget import periods
from mos.budget.exposure import Exposure
from mos.budget.models import Budget, BudgetReservation, SpendRecord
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
    # The ad campaign the spend is for, when the request names one (a budget change).
    campaign_ref: str | None = None


@dataclass(frozen=True)
class Use:
    """What uses up one window of a budget. ``used_minor`` is what the gateway counts: the
    holds of requests without a campaign yet, and for each campaign the larger of its
    reservations (held and committed) and its spend (estimated and confirmed)."""

    held_minor: int = 0
    committed_minor: int = 0
    estimated_minor: int = 0
    confirmed_minor: int = 0
    used_minor: int = 0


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


def spend_scope(b: Budget, start: date, end: date) -> list[Any]:
    """Spend the budget encloses from ``start`` to ``end`` (excluded), by currency, brand
    and channel; a planning campaign's budget further keeps only campaigns it reserved."""
    clauses: list[Any] = [
        SpendRecord.currency == b.currency,
        SpendRecord.day >= start,
        SpendRecord.day < end,
    ]
    if b.brand_id is not None:
        clauses.append(SpendRecord.brand_id == b.brand_id)
    if b.channel is not None:
        clauses.append(SpendRecord.channel == b.channel)
    return clauses


async def use(
    session: AsyncSession, b: Budget, windows: Sequence[periods.Window], now: datetime
) -> dict[date, Use]:
    """What uses up each of the budget's ``windows`` (keyed by their first day)."""
    if not windows:
        return {}
    ordered = sorted(windows)
    reserved: dict[date, dict[str | None, dict[str, int]]] = {w.start: {} for w in ordered}
    rows = await session.execute(
        select(
            BudgetReservation.window_start,
            BudgetReservation.campaign_ref,
            BudgetReservation.status,
            func.sum(BudgetReservation.amount_minor),
        )
        .where(
            BudgetReservation.budget_id == b.id,
            BudgetReservation.window_start.in_([w.start for w in ordered]),
            counting(now),
        )
        .group_by(
            BudgetReservation.window_start,
            BudgetReservation.campaign_ref,
            BudgetReservation.status,
        )
    )
    for start, ref, status, total in rows:
        by_status = reserved[start].setdefault(ref, {})
        by_status[status] = by_status.get(status, 0) + int(total)

    # A spend day counts in the window that holds its date (the ad account's day).
    index = case(
        *(
            (and_(SpendRecord.day >= w.start, SpendRecord.day < w.end), i)
            for i, w in enumerate(ordered)
        ),
        else_=None,
    ).label("w")
    q = select(
        index, SpendRecord.campaign_ref, SpendRecord.kind, func.sum(SpendRecord.amount_minor)
    ).where(*spend_scope(b, ordered[0].start, ordered[-1].end))
    spent: dict[date, dict[str, dict[str, int]]] = {w.start: {} for w in ordered}
    for i, ref, kind, total in await session.execute(
        q.group_by(index, SpendRecord.campaign_ref, SpendRecord.kind)
    ):
        if i is None:
            continue
        by_kind = spent[ordered[i].start].setdefault(ref, {})
        by_kind[kind] = by_kind.get(kind, 0) + int(total)

    out: dict[date, Use] = {}
    for w in ordered:
        res, sp = reserved[w.start], spent[w.start]
        if b.campaign_id is not None:
            # Spend is in a planning campaign only through a reservation that names it.
            sp = {ref: v for ref, v in sp.items() if ref in res}
        used = sum(res.get(None, {}).values())
        for ref in {r for r in res if r is not None} | set(sp):
            used += max(sum(res.get(ref, {}).values()), sum(sp.get(ref, {}).values()))
        out[w.start] = Use(
            held_minor=sum(v.get("held", 0) for v in res.values()),
            committed_minor=sum(v.get("committed", 0) for v in res.values()),
            estimated_minor=sum(v.get("estimated", 0) for v in sp.values()),
            confirmed_minor=sum(v.get("confirmed", 0) for v in sp.values()),
            used_minor=used,
        )
    return out


async def check(
    session: AsyncSession,
    *,
    brand_id: UUID,
    channel: str | None,
    campaign_id: UUID | None,
    exposure: Exposure,
    campaign_ref: str | None = None,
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
        spans = _windows(b, exposure)
        uses = await use(session, b, [w for w, _ in spans], now)
        for window, most in spans:
            # Counting the new hold on top of what is used is never less than ``use`` would
            # count with it (a campaign's spend may already be above its reservations).
            already = uses[window.start].used_minor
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
    return Plan(
        exposure.currency,
        tuple(holds),
        over_soft=tuple(dict.fromkeys(over_soft)),
        campaign_ref=campaign_ref,
    )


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
            campaign_ref=plan.campaign_ref,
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


async def link(session: AsyncSession, action_request_id: UUID, campaign_ref: str) -> int:
    """Name the campaign a request's reservations are for, once the platform made it."""
    result = await session.execute(
        update(BudgetReservation)
        .where(
            BudgetReservation.action_request_id == action_request_id,
            BudgetReservation.campaign_ref.is_(None),
        )
        .values(campaign_ref=campaign_ref[:300])
    )
    return int(getattr(result, "rowcount", 0) or 0)
