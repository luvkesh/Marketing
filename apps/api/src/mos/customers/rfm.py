"""Recency, frequency and value scores and the named groups they give (``rfm@1``).

Pure functions, no IO. Each customer (a customer reference) has, over the window:

- ``recency_days``: whole days from their newest order to the snapshot day;
- ``frequency``: how many orders they placed that were not fully refunded;
- ``value_minor``: what those orders were worth after refunds, in minor units.

Each measure becomes a score from 1 to 5 by where the customer stands among the brand's
customers: ``1 + floor(5 * below / n)``, where ``below`` counts customers with a worse
value (for recency, a longer wait; for the others, less). Equal values always get the same
score, so the scores do not depend on the order rows arrive in. A brand with fewer than
``MIN_CUSTOMERS`` customers has no groups: five bands of a handful of people say nothing.

Scores compare customers with each other, not with fixed days or counts, so each group's
meaning says "than most": in a young shop "longer ago than most" can be two weeks.

The groups are rules kept as data (``RULES``), checked in order; the first that matches
names the group, and ``need_attention`` takes the rest. A change to the rules or the score
is a new version: a snapshot names the version that made it.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

VERSION: Final = "rfm@1"
MIN_CUSTOMERS: Final = 10
BANDS: Final = 5


@dataclass(frozen=True)
class Rule:
    group: str
    label: str
    meaning: str
    # Inclusive score ranges for recency, frequency and value.
    r: tuple[int, int] = (1, 5)
    f: tuple[int, int] = (1, 5)
    m: tuple[int, int] = (1, 5)

    def matches(self, r: int, f: int, m: int) -> bool:
        return (
            self.r[0] <= r <= self.r[1]
            and self.f[0] <= f <= self.f[1]
            and self.m[0] <= m <= self.m[1]
        )


RULES: Final[tuple[Rule, ...]] = (
    Rule(
        "champions",
        "Best customers",
        "Among the most recent, most frequent and biggest buyers here.",
        r=(4, 5),
        f=(4, 5),
        m=(4, 5),
    ),
    Rule(
        "loyal",
        "Loyal customers",
        "Buy more often than most, and fairly recently.",
        r=(3, 5),
        f=(4, 5),
    ),
    Rule("new", "New customers", "One order, among the most recent.", r=(4, 5), f=(1, 1)),
    Rule(
        "promising",
        "Could become loyal",
        "Among the most recent, with a few orders.",
        r=(4, 5),
        f=(2, 3),
    ),
    Rule(
        "cant_lose",
        "Big spenders slipping away",
        "Buy more often and spend more than most, but longer ago than most.",
        r=(1, 2),
        f=(4, 5),
        m=(4, 5),
    ),
    Rule("at_risk", "At risk", "Several orders, but longer ago than most.", r=(1, 2), f=(3, 5)),
    Rule(
        "hibernating",
        "Gone quiet",
        "Fewer orders than most, and longer ago than most.",
        r=(1, 2),
        f=(1, 2),
    ),
)
OTHERS: Final = Rule("need_attention", "Need attention", "Somewhere in the middle.")
GROUPS: Final[tuple[Rule, ...]] = (*RULES, OTHERS)
GROUP_KEYS: Final[tuple[str, ...]] = tuple(g.group for g in GROUPS)


@dataclass(frozen=True)
class CustomerStats:
    customer_ref: str
    recency_days: int
    frequency: int
    value_minor: int


@dataclass(frozen=True)
class Scored:
    stats: CustomerStats
    r: int
    f: int
    m: int
    group: str


def _scores(values: Sequence[int], *, higher_is_better: bool) -> list[int]:
    """Score each value 1 to 5 by how many of the values are strictly worse than it."""
    n = len(values)
    ordered = sorted(values)
    out: list[int] = []
    for v in values:
        worse = bisect_left(ordered, v) if higher_is_better else n - bisect_right(ordered, v)
        # worse is at most n - 1, so the score is at most BANDS.
        out.append(1 + (BANDS * worse) // n)
    return out


def group_of(r: int, f: int, m: int) -> str:
    for rule in RULES:
        if rule.matches(r, f, m):
            return rule.group
    return OTHERS.group


def score(customers: Sequence[CustomerStats]) -> list[Scored] | None:
    """Each customer's scores and group, in the order given; None below ``MIN_CUSTOMERS``."""
    if len(customers) < MIN_CUSTOMERS:
        return None
    r = _scores([c.recency_days for c in customers], higher_is_better=False)
    f = _scores([c.frequency for c in customers], higher_is_better=True)
    m = _scores([c.value_minor for c in customers], higher_is_better=True)
    return [
        Scored(c, r[i], f[i], m[i], group_of(r[i], f[i], m[i])) for i, c in enumerate(customers)
    ]
