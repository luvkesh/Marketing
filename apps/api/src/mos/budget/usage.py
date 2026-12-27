"""How much of a budget is used, window by window (backlog 7.1.2, read side).

What counts is what the Action Gateway counts (``ledger.use``): holds that have not
expired and committed reservations, and the spend ad platforms report, each campaign's
larger of the two. A held reservation past ``expires_at`` uses nothing and reads as
``expired``. Soft budgets can be passed with an approval, and a campaign made on the
platform spends without asking, so ``remaining`` can be below zero.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Literal, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.budget import ledger, periods
from mos.budget.exposure import stored
from mos.budget.models import Budget, BudgetReservation, SpendRecord
from mos.core.errors import ProblemError

MAX_RANGE_DAYS = 400
RESERVATIONS_SHOWN = 200


@dataclass(frozen=True)
class WindowUse:
    window: periods.Window
    limit_minor: int
    use: ledger.Use

    @property
    def held_minor(self) -> int:
        return self.use.held_minor

    @property
    def committed_minor(self) -> int:
        return self.use.committed_minor

    @property
    def estimated_minor(self) -> int:
        return self.use.estimated_minor

    @property
    def confirmed_minor(self) -> int:
        return self.use.confirmed_minor

    @property
    def used_minor(self) -> int:
        return self.use.used_minor

    @property
    def ahead_minor(self) -> int:
        return self.use.ahead_minor

    @property
    def spent_through(self) -> date | None:
        return self.use.spent_through

    @property
    def remaining_minor(self) -> int:
        return self.limit_minor - self.used_minor


def today(time_zone: str, now: datetime) -> date:
    return now.astimezone(ZoneInfo(time_zone)).date()


def _current_window(b: Budget, now: datetime) -> periods.Window | None:
    """The window of today in the budget's time zone; before its first day, its first
    window; after its last day, none."""
    day = max(today(b.time_zone, now), b.starts_on)
    return periods.containing(b.period, b.starts_on, b.ends_on, day)


async def current(
    session: AsyncSession, budgets: Sequence[Budget], now: datetime | None = None
) -> dict[UUID, WindowUse | None]:
    """Each budget's window of today (or its first, when it has not started)."""
    now = now or datetime.now(UTC)
    out: dict[UUID, WindowUse | None] = {}
    for b in budgets:
        w = _current_window(b, now)
        if w is None:
            out[b.id] = None
            continue
        uses = await ledger.use(session, b, [w], now)
        out[b.id] = WindowUse(w, b.limit_minor, uses[w.start])
    return out


async def windows(
    session: AsyncSession,
    b: Budget,
    start: date | None,
    end: date | None,
    now: datetime | None = None,
) -> list[WindowUse]:
    """The budget's windows sharing a day with ``[start, end]`` (both included), newest
    first. By default the 90 days up to today, or the budget's first days when it has not
    started."""
    now = now or datetime.now(UTC)
    if end is None:
        end = max(today(b.time_zone, now), b.starts_on)
    if start is None:
        start = end - timedelta(days=89)
    if end < start:
        raise ProblemError(422, "invalid_period", "the last day is before the first")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ProblemError(422, "range_too_long", f"show at most {MAX_RANGE_DAYS} days")
    found = list(
        periods.overlapping(b.period, b.starts_on, b.ends_on, start, end + timedelta(days=1))
    )
    uses = await ledger.use(session, b, found, now)
    return [WindowUse(w, b.limit_minor, uses[w.start]) for w in reversed(found)]


ReservationStatus = Literal["held", "committed", "released", "expired"]


@dataclass(frozen=True)
class Replaced:
    """A reservation a later budget change of its campaign replaces (ledger rule): from
    ``from_day`` on it counts nothing, so it counts ``counted_minor`` in its window."""

    from_day: date
    counted_minor: int
    # Whether the platform said every change replacing it ran; until then, the ledger may
    # still count it in full.
    applied: bool


@dataclass(frozen=True)
class Reservation:
    row: BudgetReservation
    status: ReservationStatus
    replaced: Replaced | None = None


def _status(r: BudgetReservation, now: datetime) -> ReservationStatus:
    if r.status == "held" and r.expires_at <= now:
        return "expired"
    return cast(ReservationStatus, r.status)


async def _replaced(
    session: AsyncSession, b: Budget, shown: Sequence[BudgetReservation], now: datetime
) -> dict[UUID, Replaced]:
    """Of the ``shown`` reservations, those a later budget change of the same campaign
    replaces in their window, weighed as ``ledger.reserved`` weighs them (r3-03)."""
    starts = {r.window_start for r in shown if r.campaign_ref is not None}
    if not starts:
        return {}
    found = await session.execute(
        select(
            BudgetReservation.id,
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
            BudgetReservation.window_start.in_(starts),
            BudgetReservation.campaign_ref.is_not(None),
            ledger.counting(now),
        )
        .order_by(BudgetReservation.seq)
    )
    grouped: dict[tuple[date, str], list[tuple[UUID, ledger.Entry]]] = {}
    for rid, start, ref, seq, status, applied_at, amount, raw, replaces_from in found:
        entry = ledger.Entry(
            int(seq), status, applied_at is not None, int(amount), stored(raw), replaces_from
        )
        grouped.setdefault((start, str(ref)), []).append((rid, entry))
    out: dict[UUID, Replaced] = {}
    for (start, _), rows in grouped.items():
        w = periods.containing(b.period, b.starts_on, b.ends_on, start)
        if w is None or w.start != start:
            continue
        entries = [e for _, e in rows]
        weighed = ledger.weigh(entries, w, b.time_zone)
        for i, (rid, e) in enumerate(rows):
            later = [x for x in entries[i + 1 :] if x.replaces_from is not None]
            if not later:
                continue
            cut = min(x.replaces_from for x in later if x.replaces_from is not None)
            if ledger.kept(e, cut, w, b.time_zone) >= e.amount:
                continue
            out[rid] = Replaced(cut, weighed.parts[i], not any(x.in_doubt for x in later))
    return out


async def reservations(
    session: AsyncSession,
    b: Budget,
    window_start: date | None = None,
    now: datetime | None = None,
) -> list[Reservation]:
    """The newest reservations against a budget, in one window or any; those a later
    budget change replaces say from when, and what they still count."""
    now = now or datetime.now(UTC)
    q = select(BudgetReservation).where(BudgetReservation.budget_id == b.id)
    if window_start is not None:
        q = q.where(BudgetReservation.window_start == window_start)
    rows = list(
        await session.scalars(
            q.order_by(BudgetReservation.created_at.desc(), BudgetReservation.id.desc()).limit(
                RESERVATIONS_SHOWN
            )
        )
    )
    replaced = await _replaced(session, b, rows, now)
    return [Reservation(r, _status(r, now), replaced.get(r.id)) for r in rows]


@dataclass(frozen=True)
class CampaignUse:
    """One ad campaign's part of a budget window: what its reservations hold, what it spent
    and, of the two, what the budget counts. A launch's holds are made before the platform
    names its campaign: until then its line has no ``campaign_ref`` but the
    ``action_request_id`` they hold for (r3-02), so the lines add up to what is used."""

    campaign_ref: str | None
    reserved_minor: int = 0
    estimated_minor: int = 0
    confirmed_minor: int = 0
    # Where the spend was read; for a campaign that has reported nothing yet, None here
    # (the API reads them from the request its reservations hold for, ``requests_of``).
    brand_id: UUID | None = None
    channel: str | None = None
    integration_account_id: UUID | None = None
    days: int = 0
    last_read_at: datetime | None = None
    action_request_id: UUID | None = None

    @property
    def spent_minor(self) -> int:
        return self.estimated_minor + self.confirmed_minor

    @property
    def counted_minor(self) -> int:
        return max(self.reserved_minor, self.spent_minor)


async def campaigns(
    session: AsyncSession, b: Budget, window_start: date, now: datetime | None = None
) -> tuple[periods.Window, list[CampaignUse]]:
    """The ad campaigns in one window of the budget, those counting most first."""
    now = now or datetime.now(UTC)
    w = periods.containing(b.period, b.starts_on, b.ends_on, window_start)
    if w is None or w.start != window_start:
        raise ProblemError(422, "invalid_period", "not the first day of one of its windows")
    counted = (await ledger.reserved(session, b, [w], now))[w.start]
    reserved = {ref: r.counted_minor for ref, r in counted.items() if ref is not None}
    found: dict[str, CampaignUse] = {}
    for ref, brand_id, channel, account_id, kind, total, days, read_at in await session.execute(
        select(
            SpendRecord.campaign_ref,
            SpendRecord.brand_id,
            SpendRecord.channel,
            SpendRecord.integration_account_id,
            SpendRecord.kind,
            func.sum(SpendRecord.amount_minor),
            func.count(),
            func.max(SpendRecord.read_at),
        )
        .where(*ledger.spend_scope(b, w.start, w.end))
        .group_by(
            SpendRecord.campaign_ref,
            SpendRecord.brand_id,
            SpendRecord.channel,
            SpendRecord.integration_account_id,
            SpendRecord.kind,
        )
    ):
        if b.campaign_id is not None and ref not in reserved:
            continue
        c = found.get(ref) or CampaignUse(
            ref, reserved.get(ref, 0), 0, 0, brand_id, channel, account_id
        )
        found[ref] = replace(
            c,
            estimated_minor=c.estimated_minor + (int(total) if kind == "estimated" else 0),
            confirmed_minor=c.confirmed_minor + (int(total) if kind == "confirmed" else 0),
            days=c.days + int(days),
            last_read_at=max(filter(None, (c.last_read_at, read_at)), default=None),
        )
    lines: list[CampaignUse] = list(found.values())
    lines += [CampaignUse(ref, amount) for ref, amount in reserved.items() if ref not in found]
    lines += await _waiting_launches(session, b, w.start, now)
    ordered = sorted(
        lines,
        key=lambda c: (-c.counted_minor, c.campaign_ref or "", str(c.action_request_id or "")),
    )
    return w, ordered


async def _waiting_launches(
    session: AsyncSession, b: Budget, window_start: date, now: datetime
) -> list[CampaignUse]:
    """Holds not yet for a platform campaign (a launch waiting for approval or for the
    platform), one line per request; they count in full, as ``ledger.reserved`` counts them."""
    rows = await session.execute(
        select(
            BudgetReservation.action_request_id,
            func.sum(
                func.coalesce(BudgetReservation.settled_minor, BudgetReservation.amount_minor)
            ),
        )
        .where(
            BudgetReservation.budget_id == b.id,
            BudgetReservation.window_start == window_start,
            BudgetReservation.campaign_ref.is_(None),
            ledger.counting(now),
        )
        .group_by(BudgetReservation.action_request_id)
    )
    return [
        CampaignUse(None, int(total), action_request_id=request_id)
        for request_id, total in rows
        if int(total) > 0
    ]


async def requests_of(
    session: AsyncSession, budget_id: UUID, window_start: date, refs: Sequence[str]
) -> dict[str, UUID]:
    """For campaigns that only have reservations in a window: the action request each one's
    newest reservation there holds for, which names its ad account."""
    if not refs:
        return {}
    rows = await session.execute(
        select(BudgetReservation.campaign_ref, BudgetReservation.action_request_id)
        .where(
            BudgetReservation.budget_id == budget_id,
            BudgetReservation.window_start == window_start,
            BudgetReservation.campaign_ref.in_(list(refs)),
        )
        .order_by(BudgetReservation.seq)
    )
    return {str(ref): request_id for ref, request_id in rows}
