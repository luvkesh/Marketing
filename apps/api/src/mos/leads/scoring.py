"""``lead-score@1``: points for what a contact did, each halved every 30 days.

Deterministic and explainable: every score lists the facts it counted and their points.
A contact with nothing counted has no score (not zero). Opens, clicks and orders are not
counted: the app does not track email opens or clicks, and orders carry no contact.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

RULE = "lead-score@1"
WINDOW = timedelta(days=180)
HALF_LIFE_DAYS = Decimal(30)
MAX_SCORE = 100
HOT = 60
WARM = 30

FactKind = Literal["form_signup", "double_opt_in", "whatsapp_message", "broadcast_read"]
# Points for one fact, and how many of that kind count.
POINTS: dict[FactKind, tuple[int, int]] = {
    "form_signup": (20, 1),
    "double_opt_in": (30, 1),
    "whatsapp_message": (15, 3),
    "broadcast_read": (5, 4),
}
LABELS: dict[FactKind, str] = {
    "form_signup": "Signed up through a form",
    "double_opt_in": "Confirmed their sign-up by a link",
    "whatsapp_message": "Sent the brand a WhatsApp message",
    "broadcast_read": "Read a WhatsApp broadcast",
}
NOT_COUNTED = (
    "Email opens and clicks are not tracked, and orders are not linked to contacts, so "
    "neither counts yet."
)
Band = Literal["hot", "warm", "cool"]


@dataclass(frozen=True)
class Fact:
    kind: FactKind
    at: datetime


@dataclass(frozen=True)
class Counted:
    kind: FactKind
    at: datetime
    points: Decimal


@dataclass(frozen=True)
class Score:
    value: int | None
    band: Band | None
    counted: list[Counted]
    last_activity: datetime | None
    reason: str | None


def decay(points: int, at: datetime, now: datetime) -> Decimal:
    age_days = Decimal(max((now - at).total_seconds(), 0)) / Decimal(86_400)
    factor = Decimal(2) ** (-(age_days / HALF_LIFE_DAYS))
    return (Decimal(points) * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def band(value: int) -> Band:
    if value >= HOT:
        return "hot"
    if value >= WARM:
        return "warm"
    return "cool"


def score(facts: Iterable[Fact], now: datetime) -> Score:
    """The newest facts of each kind count, up to the kind's limit, inside 180 days."""
    by_kind: dict[FactKind, list[Fact]] = {}
    for fact in facts:
        if now - WINDOW <= fact.at <= now + timedelta(minutes=5):
            by_kind.setdefault(fact.kind, []).append(fact)
    counted: list[Counted] = []
    for kind, (points, limit) in POINTS.items():
        newest = sorted(by_kind.get(kind, []), key=lambda f: f.at, reverse=True)[:limit]
        counted.extend(Counted(kind, f.at, decay(points, f.at, now)) for f in newest)
    if not counted:
        return Score(None, None, [], None, "No sign-up, message or read in the last 180 days.")
    counted.sort(key=lambda c: c.at, reverse=True)
    total = sum((c.points for c in counted), Decimal(0))
    value = min(int(total.quantize(Decimal(1), rounding=ROUND_HALF_UP)), MAX_SCORE)
    return Score(value, band(value), counted, counted[0].at, None)
