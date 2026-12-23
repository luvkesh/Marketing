"""The most a spending action could cost, as its request states it (backlog 7.1.2).

A spending action (``ads.create_campaign``, ``ads.budget_change``, ``whatsapp.broadcast``)
carries ``payload["spend"]``, written by the code that builds the
platform request from the platform's own rules (for Google, up to twice an average daily
budget on a day and 30.4 times it in a month; a total budget is its total), never by a
model::

    {"currency": "INR", "first_day": "2027-01-01", "last_day": "2027-01-31",
     "time_zone": "Asia/Kolkata", "total_minor": 3100000,
     "per_day_minor": 200000, "per_month_minor": 3040000}

``total_minor`` is required: nothing spends without a most-it-can-cost. The days are the
platform account's, in its time zone; a budget kept in another zone counts a day more on
each side, since a platform day then touches two of its days.

A change to a running campaign (``ads.budget_change``) states the most the campaign can
spend from its ``first_day`` on, under the new budget, and ``replaces_from``: the first
day the campaign's earlier reservations stop counting (``mos.budget.ledger``). The change
day counts the larger of the two daily budgets: a raise replaces from today; a cut on a
running day keeps today in the earlier reservations (``replaces_from`` is tomorrow), since
today already spent under the old budget; a total budget bounds the
whole campaign, so its new reservation covers every day and replaces from the first.
``run_by`` (optional) is the day by which the change must have run: committed on it or
later, its hold has lapsed (``mos.budget.ledger.late``).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from mos.budget import periods
from mos.budget.models import MAX_LIMIT_MINOR

MAX_DAYS = 3 * 366


class UnreadableSpendError(ValueError):
    pass


@dataclass(frozen=True)
class Exposure:
    currency: str
    first_day: date
    last_day: date  # included
    time_zone: str
    total_minor: int
    per_day_minor: int | None = None
    per_month_minor: int | None = None
    # The first day the campaign's earlier reservations stop counting (a budget change).
    replaces_from: date | None = None
    # The day by which the change must have run: on it or later its hold has lapsed.
    run_by: date | None = None

    def until(self, day: date) -> "Exposure | None":
        """The same spend kept to the days before ``day``; None when none is left."""
        if day <= self.first_day:
            return None
        return replace(self, last_day=min(self.last_day, day - timedelta(days=1)))

    def as_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "currency": self.currency,
            "first_day": self.first_day.isoformat(),
            "last_day": self.last_day.isoformat(),
            "time_zone": self.time_zone,
            "total_minor": self.total_minor,
        }
        for key in ("per_day_minor", "per_month_minor"):
            if getattr(self, key) is not None:
                out[key] = getattr(self, key)
        if self.replaces_from is not None:
            out["replaces_from"] = self.replaces_from.isoformat()
        if self.run_by is not None:
            out["run_by"] = self.run_by.isoformat()
        return out

    def most_in(self, window: periods.Window, time_zone: str) -> int:
        """The most this could spend in a budget's window (kept in ``time_zone``)."""
        start, end = self.first_day, self.last_day + timedelta(days=1)
        if time_zone != self.time_zone:
            start, end = start - timedelta(days=1), end + timedelta(days=1)
        lo, hi = max(start, window.start), min(end, window.end)
        if lo >= hi:
            return 0
        bounds = [self.total_minor]
        if self.per_day_minor is not None:
            bounds.append(self.per_day_minor * (hi - lo).days)
        if self.per_month_minor is not None:
            bounds.append(self.per_month_minor * _months(lo, hi))
        return min(bounds)


def _months(start: date, end: date) -> int:
    """Calendar months that ``[start, end)`` touches."""
    last = end - timedelta(days=1)
    return (last.year - start.year) * 12 + last.month - start.month + 1


def _amount(raw: dict[str, Any], key: str) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= MAX_LIMIT_MINOR:
        raise UnreadableSpendError(f"spend.{key} must be a whole number of minor units above 0")
    return value


def _optional(raw: dict[str, Any], key: str) -> int | None:
    return None if raw.get(key) is None else _amount(raw, key)


def _day(raw: dict[str, Any], key: str) -> date:
    value = raw.get(key)
    if isinstance(value, str) and len(value) == 10:
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise UnreadableSpendError(f"spend.{key} must be a day (YYYY-MM-DD)")


def parse(payload: Mapping[str, Any]) -> Exposure:
    raw = payload.get("spend")
    if not isinstance(raw, dict):
        raise UnreadableSpendError("the request does not state the most it can spend")
    currency = raw.get("currency")
    if not (isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency)):
        raise UnreadableSpendError("spend.currency must be an ISO 4217 code")
    first, last = _day(raw, "first_day"), _day(raw, "last_day")
    if last < first:
        raise UnreadableSpendError("spend.last_day is before spend.first_day")
    if (last - first).days >= MAX_DAYS:
        raise UnreadableSpendError("a spend may run at most three years")
    zone = raw.get("time_zone")
    try:
        periods.check_time_zone(zone if isinstance(zone, str) else "")
    except ValueError as exc:
        raise UnreadableSpendError(f"spend.time_zone: {exc}") from None
    replaces_from = None
    if raw.get("replaces_from") is not None:
        replaces_from = _day(raw, "replaces_from")
        if not first <= replaces_from <= last:
            raise UnreadableSpendError(
                "spend.replaces_from is a day from spend.first_day to spend.last_day"
            )
    return Exposure(
        currency=currency,
        first_day=first,
        last_day=last,
        time_zone=str(zone),
        total_minor=_amount(raw, "total_minor"),
        per_day_minor=_optional(raw, "per_day_minor"),
        per_month_minor=_optional(raw, "per_month_minor"),
        replaces_from=replaces_from,
        run_by=_day(raw, "run_by") if raw.get("run_by") is not None else None,
    )


def stored(raw: object) -> Exposure | None:
    """A reservation's stored spend; None when there is none or it no longer reads."""
    if not isinstance(raw, dict):
        return None
    try:
        return parse({"spend": raw})
    except UnreadableSpendError:
        return None
