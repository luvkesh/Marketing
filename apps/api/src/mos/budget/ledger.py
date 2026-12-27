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

A change to a running campaign's budget (7.4.3) reserves the most the campaign can spend
from a day on under the new budget, and replaces the campaign's earlier reservations from
``replaces_from``: they count only their days before it (``Exposure.until``), so the
ledger never counts the old budget and the new one for the same days. Until the platform
says the change ran, it may not have, so the campaign counts the larger of the two ways
(the change ran, or it did not and the earlier reservations still count in full); a
change still in doubt is never cut by a later one, since it may yet run after it. A
change that keeps a day of the earlier reservations (a daily budget changed today keeps
today) must run before ``replaces_from``: committed later, its hold has lapsed.

A committed reservation may be settled (``settle``, 6.6.2 part 3b): lowered to what its
action is now known to cost at most in its window (a broadcast once Meta reported what it
charged), and counted at that. Settling only ever lowers, never below zero, and never raises
a reservation again, not even back to what it held: the room it gave back may already be
held by another request, so raising it could take a hard budget past its limit.
"""

import itertools
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.budget import periods
from mos.budget.exposure import Exposure, days_touched, stored
from mos.budget.models import Budget, BudgetReservation, SpendRecord
from mos.core.db import OrgContext
from mos.core.money import format_minor

# "withdrawn": the person who asked turned their own request down, which is not a rejection.
RELEASE_REASONS = ("failed", "rejected", "withdrawn", "expired")
# Changes of one campaign in doubt at once that are weighed one way and the other; past
# this, each counts in full and cuts nothing (never less than any way they could go).
MAX_IN_DOUBT = 6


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
    exposure: Exposure | None = None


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
    # The part of ``used_minor`` set aside for days of the window still to come: a running
    # campaign's reservation is the most it can spend up to its last day, not what it has
    # spent. The gateway does not read it; a forecast leaves it out of the daily rate
    # (``mos.budget.pacing``).
    ahead_minor: int = 0
    # The last day of the window with spend reported; None when none is. A forecast reads
    # its daily rate over the days up to it: platforms report complete days, so today (and
    # any day not read yet) has no spend to read (``mos.budget.pacing``).
    spent_through: date | None = None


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
    # The budget's days the spend's days share a moment with (the real zone offset).
    start, end = days_touched(
        exposure.first_day,
        exposure.last_day + timedelta(days=1),
        exposure.time_zone,
        b.time_zone,
    )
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


@dataclass(frozen=True)
class Entry:
    seq: int
    status: str
    applied: bool
    amount: int
    exposure: Exposure | None
    replaces_from: date | None

    @property
    def replacing(self) -> bool:
        return self.replaces_from is not None

    @property
    def in_doubt(self) -> bool:
        """A change the platform has not said it ran: it may not have, or may run later."""
        return self.replacing and not (self.status == "committed" and self.applied)


@dataclass(frozen=True)
class Reserved:
    """What one campaign's reservations count in one window, and how much of that is held
    or committed."""

    counted_minor: int = 0
    held_minor: int = 0
    committed_minor: int = 0
    # Of ``counted_minor``, what is for days of the window after ``today``.
    ahead_minor: int = 0
    # What each reservation counts (in the order weighed, oldest first): an earlier one a
    # budget change replaces counts only its days before the change (r3-03).
    parts: tuple[int, ...] = ()


def _ahead(r: Entry, cut: date | None, window: periods.Window, today: date | None) -> bool:
    """Whether what ``r`` counts in the window is for days still to come: its spend, kept
    to the days before ``cut`` as ``_part`` keeps it, runs past ``today`` in the window."""
    if today is None or r.exposure is None:
        return False
    last = r.exposure.last_day
    if cut is not None and not r.in_doubt:
        last = min(last, cut - timedelta(days=1))
    return min(last, window.end - timedelta(days=1)) > today


def _part(r: Entry, cut: date | None, window: periods.Window, time_zone: str) -> int:
    """What ``r`` counts in the window when later changes replace it from ``cut``."""
    if cut is None or r.exposure is None or r.in_doubt:
        return r.amount
    kept = r.exposure.until(cut)
    return 0 if kept is None else min(r.amount, kept.most_in(window, time_zone))


def kept(r: Entry, cut: date, window: periods.Window, time_zone: str) -> int:
    """What ``r`` counts in the window once a budget change from ``cut`` has run (a change
    still in doubt itself is never cut)."""
    return _part(r, cut, window, time_zone)


def _weigh(
    rows: Sequence[Entry],
    ran: Collection[int],
    window: periods.Window,
    time_zone: str,
    *,
    every: bool = False,
    today: date | None = None,
) -> Reserved:
    """One campaign's reservations (oldest first) when the changes in doubt numbered in
    ``ran`` ran and the others did not; with ``every``, those others count and cut
    nothing. With ``today``, also how much of it is for days still to come."""
    held = committed = ahead = 0
    parts = [0] * len(rows)
    cut: date | None = None
    for i in reversed(range(len(rows))):
        r = rows[i]
        runs = not r.in_doubt or i in ran
        if not runs and not every:
            continue
        amount = _part(r, cut, window, time_zone)
        parts[i] = amount
        if r.status == "held":
            held += amount
        else:
            committed += amount
        if _ahead(r, cut, window, today):
            ahead += amount
        if runs and r.replaces_from is not None:
            cut = r.replaces_from if cut is None else min(cut, r.replaces_from)
    return Reserved(held + committed, held, committed, ahead, tuple(parts))


def weigh(
    rows: Sequence[Entry], window: periods.Window, time_zone: str, today: date | None = None
) -> Reserved:
    """The most one campaign's reservations may come to in a window, whichever way the
    changes in doubt go."""
    doubt = [i for i, r in enumerate(rows) if r.in_doubt]
    if len(doubt) > MAX_IN_DOUBT:
        return _weigh(rows, (), window, time_zone, every=True, today=today)
    ways = (
        _weigh(rows, ran, window, time_zone, today=today)
        for n in range(len(doubt) + 1)
        for ran in itertools.combinations(doubt, n)
    )
    return max(ways, key=lambda w: w.counted_minor)


@dataclass(frozen=True)
class Pending:
    """A budget change being decided: weighed as held, after every reservation."""

    campaign_ref: str
    exposure: Exposure


async def reserved(
    session: AsyncSession,
    b: Budget,
    windows: Sequence[periods.Window],
    now: datetime,
    pending: Pending | None = None,
) -> dict[date, dict[str | None, Reserved]]:
    """What the reservations of each campaign count in each of the budget's ``windows``
    (keyed by their first day); ``None`` gathers those not yet for a campaign."""
    if not windows:
        return {}
    grouped: dict[date, dict[str | None, list[Entry]]] = {w.start: {} for w in windows}
    found = await session.execute(
        select(
            BudgetReservation.window_start,
            BudgetReservation.campaign_ref,
            BudgetReservation.seq,
            BudgetReservation.status,
            BudgetReservation.applied_at,
            func.coalesce(BudgetReservation.settled_minor, BudgetReservation.amount_minor),
            BudgetReservation.exposure,
            BudgetReservation.replaces_from,
        )
        .where(
            BudgetReservation.budget_id == b.id,
            BudgetReservation.window_start.in_([w.start for w in windows]),
            counting(now),
        )
        .order_by(BudgetReservation.seq)
    )
    for start, ref, seq, status, applied_at, amount, raw, replaces_from in found:
        row = Entry(
            int(seq), status, applied_at is not None, int(amount), stored(raw), replaces_from
        )
        grouped[start].setdefault(ref, []).append(row)
    if pending is not None:
        for w in windows:
            most = pending.exposure.most_in(w, b.time_zone)
            if most > 0:
                grouped[w.start].setdefault(pending.campaign_ref, []).append(
                    Entry(
                        2**63,
                        "held",
                        False,
                        most,
                        pending.exposure,
                        pending.exposure.replaces_from,
                    )
                )
    today = now.astimezone(ZoneInfo(b.time_zone)).date()
    out: dict[date, dict[str | None, Reserved]] = {}
    for w in windows:
        out[w.start] = {}
        for ref, rows in grouped[w.start].items():
            if ref is None:
                held = sum(r.amount for r in rows if r.status == "held")
                committed = sum(r.amount for r in rows if r.status != "held")
                ahead = sum(r.amount for r in rows if _ahead(r, None, w, today))
                parts = tuple(r.amount for r in rows)
                out[w.start][ref] = Reserved(held + committed, held, committed, ahead, parts)
            else:
                out[w.start][ref] = weigh(rows, w, b.time_zone, today)
    return out


async def use(
    session: AsyncSession,
    b: Budget,
    windows: Sequence[periods.Window],
    now: datetime,
    pending: Pending | None = None,
) -> dict[date, Use]:
    """What uses up each of the budget's ``windows`` (keyed by their first day); with
    ``pending``, as it would once that change is held."""
    if not windows:
        return {}
    ordered = sorted(windows)
    reservations = await reserved(session, b, ordered, now, pending)

    # A spend day counts in the window that holds its date (the ad account's day).
    index = case(
        *(
            (and_(SpendRecord.day >= w.start, SpendRecord.day < w.end), i)
            for i, w in enumerate(ordered)
        ),
        else_=None,
    ).label("w")
    q = select(
        index,
        SpendRecord.campaign_ref,
        SpendRecord.kind,
        func.sum(SpendRecord.amount_minor),
        func.max(SpendRecord.day),
    ).where(*spend_scope(b, ordered[0].start, ordered[-1].end))
    spent: dict[date, dict[str, dict[str, int]]] = {w.start: {} for w in ordered}
    last_days: dict[date, dict[str, date]] = {w.start: {} for w in ordered}
    for i, ref, kind, total, last in await session.execute(
        q.group_by(index, SpendRecord.campaign_ref, SpendRecord.kind)
    ):
        if i is None:
            continue
        by_kind = spent[ordered[i].start].setdefault(ref, {})
        by_kind[kind] = by_kind.get(kind, 0) + int(total)
        seen = last_days[ordered[i].start]
        seen[ref] = max(last, seen.get(ref, last))

    out: dict[date, Use] = {}
    for w in ordered:
        res, sp = reservations[w.start], spent[w.start]
        if b.campaign_id is not None:
            # Spend is in a planning campaign only through a reservation that names it.
            sp = {ref: v for ref, v in sp.items() if ref in res}
        through = max((d for ref, d in last_days[w.start].items() if ref in sp), default=None)
        used = res[None].counted_minor if None in res else 0
        for ref in {r for r in res if r is not None} | set(sp):
            mine = res[ref].counted_minor if ref in res else 0
            used += max(mine, sum(sp.get(ref, {}).values()))
        out[w.start] = Use(
            held_minor=sum(v.held_minor for v in res.values()),
            committed_minor=sum(v.committed_minor for v in res.values()),
            estimated_minor=sum(v.get("estimated", 0) for v in sp.values()),
            confirmed_minor=sum(v.get("confirmed", 0) for v in sp.values()),
            used_minor=used,
            ahead_minor=sum(v.ahead_minor for v in res.values()),
            spent_through=through,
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
    """Lock the enclosing budgets and decide. The locks last until the transaction ends.

    A spend that replaces a campaign's earlier reservations (``replaces_from``) is weighed
    as the ledger will count it once held; any other is counted on top of what is used."""
    now = now or datetime.now(UTC)
    if exposure.replaces_from is not None and campaign_ref is None:
        raise ValueError("a spend that replaces earlier reservations names its campaign")
    pending = (
        Pending(campaign_ref, exposure)
        if exposure.replaces_from is not None and campaign_ref is not None
        else None
    )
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
                f"no active budget in {exposure.currency} covers this spend; make one on "
                "the Budgets page first",
                {"currency": exposure.currency},
            ),
        )
    holds: list[Hold] = []
    over_soft: list[UUID] = []
    for b in budgets:
        spans = _windows(b, exposure)
        uses = await use(session, b, [w for w, _ in spans], now)
        after = await use(session, b, [w for w, _ in spans], now, pending) if pending else {}
        for window, most in spans:
            # Counting the new hold on top of what is used is never less than ``use`` would
            # count with it (a campaign's spend may already be above its reservations).
            already = uses[window.start].used_minor
            needed = after[window.start].used_minor - already if pending else most
            over = already + needed > b.limit_minor
            if over and b.hard:
                return Plan(
                    exposure.currency,
                    refusal=Refusal(
                        "budget_exceeded",
                        refused_text(b, window, already, needed, more=pending is not None),
                        {
                            "budget_id": str(b.id),
                            "window_start": window.start.isoformat(),
                            "window_end": window.end.isoformat(),
                            "limit_minor": b.limit_minor,
                            "used_minor": already,
                            "needed_minor": needed,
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
        exposure=exposure,
    )


def _day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def refused_text(
    b: Budget, window: periods.Window, used_minor: int, needed_minor: int, *, more: bool
) -> str:
    """The refusal people read, in plain words: amounts in the budget's currency and the
    window's days with its last day (a window's ``end`` is the day after it)."""
    last = window.end - timedelta(days=1)
    days = _day(window.start) if last == window.start else f"{_day(window.start)} to {_day(last)}"
    limit = format_minor(b.limit_minor, b.currency)
    could = format_minor(needed_minor, b.currency)
    if used_minor > b.limit_minor:
        # Lowered below what was already used, or spent past it on the platform: say by how
        # much, as the budget page does, not "nothing left".
        over = format_minor(used_minor - b.limit_minor, b.currency)
        state = f"is already {over} over its limit of {limit} for {days}"
    else:
        left = format_minor(b.limit_minor - used_minor, b.currency)
        state = f"has {left} of {limit} left for {days}"
    return f"the hard budget “{b.name}” {state}; this could spend {could}{' more' if more else ''}"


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
            exposure=plan.exposure.as_json() if plan.exposure is not None else None,
            replaces_from=(
                plan.exposure.replaces_from
                if plan.exposure is not None and plan.campaign_ref is not None
                else None
            ),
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
    if any(late(r, now) for r in found):
        return False
    for r in found:
        if r.status == "held":
            r.status, r.committed_at = "committed", now
    await session.flush()
    return True


def late(r: BudgetReservation, now: datetime) -> bool:
    """A change that keeps days of the campaign's earlier reservations runs before the day
    they stop counting: run on it or after, those days would be counted at the new budget
    only, though the old one still ran on them."""
    e = stored(r.exposure)
    if e is None:
        return False
    today = now.astimezone(ZoneInfo(e.time_zone)).date()
    if e.run_by is not None:
        return today >= e.run_by
    if r.replaces_from is None or r.replaces_from <= e.first_day:
        return False
    return today >= r.replaces_from


async def applied(
    session: AsyncSession, action_request_id: UUID, now: datetime | None = None
) -> int:
    """The platform said the action ran: a change it held is no longer in doubt."""
    result = await session.execute(
        update(BudgetReservation)
        .where(
            BudgetReservation.action_request_id == action_request_id,
            BudgetReservation.status == "committed",
            BudgetReservation.applied_at.is_(None),
        )
        .values(applied_at=now or datetime.now(UTC))
    )
    return int(getattr(result, "rowcount", 0) or 0)


async def release(
    session: AsyncSession, action_request_id: UUID, reason: str, now: datetime | None = None
) -> int:
    """Free what the request holds or committed (it failed, was rejected, withdrawn or
    expired)."""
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


async def of_request_locked(
    session: AsyncSession, action_request_id: UUID
) -> list[tuple[BudgetReservation, Budget]]:
    """A request's reservations, locked, each with its budget (for its time zone)."""
    rows = await session.execute(
        select(BudgetReservation, Budget)
        .join(Budget, Budget.id == BudgetReservation.budget_id)
        .where(BudgetReservation.action_request_id == action_request_id)
        .order_by(BudgetReservation.budget_id, BudgetReservation.window_start)
        .with_for_update(of=BudgetReservation)
    )
    return [(r, b) for r, b in rows]


def settled_amount(r: BudgetReservation, amount_minor: int) -> int | None:
    """What ``settle`` would lower ``r`` to: None when it stays as it counts now (not
    committed, or ``amount_minor`` is not below what it counts)."""
    if r.status != "committed":
        return None
    lowered = max(amount_minor, 0)
    return lowered if lowered < r.counted_minor else None


async def settle(
    session: AsyncSession, r: BudgetReservation, amount_minor: int, now: datetime | None = None
) -> bool:
    """Lower a committed reservation (locked by the caller) to the most its action can still
    cost in its window; True when it changed. Never raises it: a held reservation (its action
    has not run), a released one, or an amount not below what it counts changes nothing."""
    lowered = settled_amount(r, amount_minor)
    if lowered is None:
        return False
    r.settled_minor, r.settled_at = lowered, now or datetime.now(UTC)
    await session.flush()
    return True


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
