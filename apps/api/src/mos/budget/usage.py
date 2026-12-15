"""How much of a budget is used, window by window (backlog 7.1.2, read side).

What counts is what the Action Gateway counts (``ledger.counting``): holds that have not
expired, and committed reservations. A held reservation past ``expires_at`` uses nothing
and reads as ``expired``. Soft budgets can be passed with an approval, so ``remaining``
can be below zero there; hard budgets never go below zero.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from mos.budget import periods
from mos.budget.ledger import counting
from mos.budget.models import Budget, BudgetReservation
from mos.core.errors import ProblemError

MAX_RANGE_DAYS = 400
RESERVATIONS_SHOWN = 200


@dataclass(frozen=True)
class WindowUse:
    window: periods.Window
    limit_minor: int
    held_minor: int = 0
    committed_minor: int = 0

    @property
    def used_minor(self) -> int:
        return self.held_minor + self.committed_minor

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


async def _sums(
    session: AsyncSession, keys: Sequence[tuple[UUID, date]], now: datetime
) -> dict[tuple[UUID, date, str], int]:
    if not keys:
        return {}
    rows = await session.execute(
        select(
            BudgetReservation.budget_id,
            BudgetReservation.window_start,
            BudgetReservation.status,
            func.sum(BudgetReservation.amount_minor),
        )
        .where(
            tuple_(BudgetReservation.budget_id, BudgetReservation.window_start).in_(keys),
            counting(now),
        )
        .group_by(
            BudgetReservation.budget_id, BudgetReservation.window_start, BudgetReservation.status
        )
    )
    return {(bid, start, status): int(total) for bid, start, status, total in rows}


def _use(b: Budget, w: periods.Window, sums: dict[tuple[UUID, date, str], int]) -> WindowUse:
    return WindowUse(
        w,
        b.limit_minor,
        held_minor=sums.get((b.id, w.start, "held"), 0),
        committed_minor=sums.get((b.id, w.start, "committed"), 0),
    )


async def current(
    session: AsyncSession, budgets: Sequence[Budget], now: datetime | None = None
) -> dict[UUID, WindowUse | None]:
    """Each budget's window of today (or its first, when it has not started), in one query."""
    now = now or datetime.now(UTC)
    windows = {b.id: _current_window(b, now) for b in budgets}
    sums = await _sums(session, [(i, w.start) for i, w in windows.items() if w], now)
    out: dict[UUID, WindowUse | None] = {}
    for b in budgets:
        w = windows[b.id]
        out[b.id] = _use(b, w, sums) if w else None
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
    sums = await _sums(session, [(b.id, w.start) for w in found], now)
    return [_use(b, w, sums) for w in reversed(found)]


ReservationStatus = Literal["held", "committed", "released", "expired"]


@dataclass(frozen=True)
class Reservation:
    row: BudgetReservation
    status: ReservationStatus


def _status(r: BudgetReservation, now: datetime) -> ReservationStatus:
    if r.status == "held" and r.expires_at <= now:
        return "expired"
    return cast(ReservationStatus, r.status)


async def reservations(
    session: AsyncSession,
    budget_id: UUID,
    window_start: date | None = None,
    now: datetime | None = None,
) -> list[Reservation]:
    """The newest reservations against a budget, in one window or any."""
    now = now or datetime.now(UTC)
    q = select(BudgetReservation).where(BudgetReservation.budget_id == budget_id)
    if window_start is not None:
        q = q.where(BudgetReservation.window_start == window_start)
    rows = await session.scalars(
        q.order_by(BudgetReservation.created_at.desc(), BudgetReservation.id.desc()).limit(
            RESERVATIONS_SHOWN
        )
    )
    return [Reservation(r, _status(r, now)) for r in rows]
