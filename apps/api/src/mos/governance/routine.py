"""Routine rules computed in code (AUTONOMY_POLICY.md §3 and §5): what makes an action
"routine", so an agent at L4 may run it without a person. No model decides any of this.

The calling module gathers the facts (what changed before) and passes the verdict to
``governance.service.submit(routine=...)``; the gateway uses it only for agents at L4 and
above. A person acting directly is never limited by it.

``ads.budget_change`` (backlog 7.4.3): a campaign's budget may move at most
``BUDGET_PERCENT`` percent per ``BUDGET_WINDOW``. Every change the campaign had in the
24 hours before counts with its full size, up and down alike (a raise then a cut moves the
budget twice), against the budget before the first of them; the new change is added on
top. Integers only: ``moved * 100 <= BUDGET_PERCENT * base``. A base of zero or less is
never routine.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

BUDGET_PERCENT: Final = 20
BUDGET_WINDOW: Final = timedelta(hours=24)


@dataclass(frozen=True)
class BudgetStep:
    """A budget change the campaign had (asked for, ran or ran and was judged)."""

    at: datetime
    previous_minor: int
    budget_minor: int


def budget_change_routine(
    earlier: Iterable[BudgetStep], previous_minor: int, budget_minor: int, now: datetime
) -> bool:
    """Whether a change from ``previous_minor`` to ``budget_minor`` at ``now`` stays within
    the routine limit, with the campaign's ``earlier`` changes."""
    recent = sorted((s for s in earlier if now - BUDGET_WINDOW < s.at <= now), key=lambda s: s.at)
    base = recent[0].previous_minor if recent else previous_minor
    if base <= 0:
        return False
    moved = sum(abs(s.budget_minor - s.previous_minor) for s in recent)
    moved += abs(budget_minor - previous_minor)
    return moved * 100 <= BUDGET_PERCENT * base
