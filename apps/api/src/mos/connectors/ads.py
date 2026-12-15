"""The product's own ad action payloads, the same on every platform (backlog 7.2.1).

``ads.create_campaign``::

    {"campaign_key": "camp-0193…", "name": "Monsoon fares", "objective": "OUTCOME_TRAFFIC",
     "budget": {"kind": "daily", "amount_minor": 200000},
     "first_day": "2027-01-01", "last_day": "2027-01-31", "time_zone": "Asia/Kolkata",
     "spend": {…}, "activate": true}

``campaign_key`` stays the same over every attempt of one creation (each attempt after an
unknown answer is its own gateway request with its own idempotency key), so the campaign
is found again by its tag in its name (``tag``). ``objective`` is the platform's own value
(Meta's ``OUTCOME_*``, Google's advertising channel type). ``spend`` is what the gateway
held (``mos.budget.exposure``): ``exposure`` writes it from the platform's rules, and a
connector refuses a campaign whose most-it-can-spend is above it.

``ads.budget_change``: ``{"campaign_ref", "budget", "first_day", "last_day", "time_zone",
"spend"}`` for the days left (``first_day`` is the first day the new budget applies); its
``spend.replaces_from`` says from which day the campaign's earlier reservations stop
counting (``mos.budget.ledger``).
``ads.pause`` and ``ads.resume`` (turn a paused campaign on again, within its days and
what its launch reserved): ``{"campaign_ref"}``.
"""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Final

from mos.connectors.sdk import AdBudget, Ads, PermanentError
from mos.core.money import exponent

CREATE: Final = "ads.create_campaign"
BUDGET: Final = "ads.budget_change"
PAUSE: Final = "ads.pause"
RESUME: Final = "ads.resume"
ACTIONS: Final = (CREATE, BUDGET, PAUSE, RESUME)
SPEND: Final = "campaign_spend"
MAX_NAME: Final = 200
MAX_DAYS: Final = 366
_TAG = re.compile(r" \[mos ([0-9a-f]{10})\]$")


def tag(campaign_key: str) -> str:
    return hashlib.sha256(campaign_key.encode()).hexdigest()[:10]


def tagged(name: str, campaign_key: str) -> str:
    """The name the platform keeps: the person's name and the product's tag."""
    return f"{name} [mos {tag(campaign_key)}]"


def tag_of(name: str) -> str | None:
    found = _TAG.search(name)
    return found.group(1) if found else None


def untagged(name: str) -> str:
    return _TAG.sub("", name)


# Platform amounts at the connector boundary, never through a float.


def from_units(value: int | str, currency: str, units_per_major: int) -> int:
    """A platform amount counted in ``units_per_major`` per currency unit (Meta's offset,
    Google's micros 1,000,000) in minor units, rounded half up when it does not divide."""
    scaled = Decimal(int(value)) * (Decimal(10) ** exponent(currency)) / Decimal(units_per_major)
    return int(scaled.to_integral_value(rounding=ROUND_HALF_UP))


def to_units(minor: int, currency: str, units_per_major: int, *, up: bool = False) -> int:
    """Minor units as a platform amount; a cap is rounded down so it never allows more."""
    scaled = Decimal(minor) * Decimal(units_per_major) / (Decimal(10) ** exponent(currency))
    return int(scaled.to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR))


def decimal_minor(value: str, currency: str) -> int:
    """A decimal string in currency units ("5339.5") in minor units, rounded half up."""
    scaled = Decimal(value).scaleb(exponent(currency))
    return int(scaled.to_integral_value(rounding=ROUND_HALF_UP))


# The most a budget can spend, from the platform's documented rules.


def _ceil_ratio(amount: int, ratio: tuple[int, int]) -> int:
    n, d = ratio
    return -(-amount * n // d)


def _month_spans(first: date, last: date) -> list[int]:
    """Days of ``first``..``last`` in each calendar month they touch."""
    spans, day = [], first
    while day <= last:
        nxt = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
        end = min(last, nxt - timedelta(days=1))
        spans.append((end - day).days + 1)
        day = end + timedelta(days=1)
    return spans


def exposure(
    ads: Ads, budget: AdBudget, first_day: date, last_day: date, time_zone: str, currency: str
) -> dict[str, Any]:
    """``payload["spend"]`` for a budget over ``first_day``..``last_day`` (included)."""
    if last_day < first_day:
        raise ValueError("the last day is before the first")
    if budget.amount_minor <= 0:
        raise ValueError("a budget is above zero")
    out: dict[str, Any] = {
        "currency": currency,
        "first_day": first_day.isoformat(),
        "last_day": last_day.isoformat(),
        "time_zone": time_zone,
    }
    if budget.kind == "lifetime":
        out["total_minor"] = budget.amount_minor
        return out
    per_day = _ceil_ratio(budget.amount_minor, ads.day_most)
    out["per_day_minor"] = per_day
    spans = _month_spans(first_day, last_day)
    if ads.month_most is None:
        out["total_minor"] = per_day * sum(spans)
        return out
    per_month = _ceil_ratio(budget.amount_minor, ads.month_most)
    out["per_month_minor"] = per_month
    out["total_minor"] = sum(min(per_day * days, per_month) for days in spans)
    return out


# Reading the payloads.


@dataclass(frozen=True)
class Spend:
    currency: str
    first_day: date
    last_day: date
    time_zone: str
    total_minor: int


@dataclass(frozen=True)
class Create:
    campaign_key: str
    name: str
    objective: str
    budget: AdBudget
    first_day: date
    last_day: date
    time_zone: str
    spend: Spend
    activate: bool


@dataclass(frozen=True)
class BudgetChange:
    campaign_ref: str
    budget: AdBudget
    first_day: date
    last_day: date
    time_zone: str
    spend: Spend


def _text(payload: Mapping[str, Any], key: str, most: int = MAX_NAME) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > most:
        raise PermanentError(f"{key} is text of 1 to {most} characters")
    return value.strip()


def _day(payload: Mapping[str, Any], key: str) -> date:
    value = payload.get(key)
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise PermanentError(f"{key} is a day (YYYY-MM-DD)") from None


def _budget(payload: Mapping[str, Any]) -> AdBudget:
    raw = payload.get("budget")
    if not isinstance(raw, Mapping):
        raise PermanentError("budget is {kind, amount_minor}")
    kind, amount = raw.get("kind"), raw.get("amount_minor")
    if kind not in ("daily", "lifetime"):
        raise PermanentError("budget.kind is daily or lifetime")
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise PermanentError("budget.amount_minor is a whole number above 0")
    return AdBudget(kind, amount)


def _spend(payload: Mapping[str, Any]) -> Spend:
    raw = payload.get("spend")
    if not isinstance(raw, Mapping):
        raise PermanentError("a spending action states its spend")
    total = raw.get("total_minor")
    if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
        raise PermanentError("spend.total_minor is a whole number above 0")
    return Spend(
        str(raw.get("currency", "")),
        _day(raw, "first_day"),
        _day(raw, "last_day"),
        str(raw.get("time_zone", "")),
        total,
    )


def _days(payload: Mapping[str, Any]) -> tuple[date, date, str]:
    first, last = _day(payload, "first_day"), _day(payload, "last_day")
    if last < first:
        raise PermanentError("the last day is before the first")
    if (last - first).days + 1 > MAX_DAYS:
        raise PermanentError(f"a campaign runs at most {MAX_DAYS} days at a time")
    return first, last, _text(payload, "time_zone", 64)


def read_create(payload: Mapping[str, Any]) -> Create:
    first, last, zone = _days(payload)
    return Create(
        _text(payload, "campaign_key", 120),
        _text(payload, "name", MAX_NAME - 20),
        _text(payload, "objective", 60),
        _budget(payload),
        first,
        last,
        zone,
        _spend(payload),
        payload.get("activate", True) is not False,
    )


def read_budget_change(payload: Mapping[str, Any]) -> BudgetChange:
    first, last, zone = _days(payload)
    return BudgetChange(
        _text(payload, "campaign_ref", 200), _budget(payload), first, last, zone, _spend(payload)
    )


def check_reserved(
    ads: Ads,
    budget: AdBudget,
    first_day: date,
    last_day: date,
    time_zone: str,
    spend: Spend,
    currency: str,
) -> int:
    """The platform caps too: refuse a budget that could spend more than was reserved for
    it, in another currency or other days. Returns the reserved total."""
    if spend.currency != currency:
        raise PermanentError(f"the ad account spends {currency}, the reservation {spend.currency}")
    if (spend.first_day, spend.last_day, spend.time_zone) != (first_day, last_day, time_zone):
        raise PermanentError("the reservation covers other days than the campaign")
    most = exposure(ads, budget, first_day, last_day, time_zone, currency)["total_minor"]
    if most > spend.total_minor:
        raise PermanentError(
            f"the budget could spend {most} minor units, more than the {spend.total_minor} reserved"
        )
    return spend.total_minor
