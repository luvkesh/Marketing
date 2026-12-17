"""Routine rules for the optimization engine's changes to a paid campaign (backlog 8.4.1,
AUTONOMY_POLICY.md §3 and §5), computed in code: no model decides any of this.

An agent at L4 runs an action without a person only when it is routine. For the
optimization engine (``ENGINE``, an agent of ``paid_media`` delegated exactly
``ads.pause`` and ``ads.budget_change`` in code) that is:

- ``ads.budget_change``: the change comes from an optimization decision whose sufficiency
  gate passed and whose chosen candidate is a budget change, AND it stays within
  ``mos.governance.routine`` (at most 20% of the campaign's budget per 24 hours, every
  change in the window counting in full), AND within ``WEEK_PERCENT`` (10%) of each of the
  channel's monthly budgets in force per ``WEEK_WINDOW`` (7 days), summed over every budget
  change in the week on a campaign that budget covers. A change's size against a month is
  the most it can move the month's spend: a daily budget's change times the days of the
  month window, a total budget's change in full. Only in the budget's own currency: a
  campaign in another currency, or no monthly budget for the channel at all, is not
  routine.
- ``ads.pause``: only when it comes from an optimization decision whose gate passed and
  whose chosen candidate is ``pause``.
- anything else, or any doubt (a missing or mistyped field, a zero or negative budget, an
  unknown kind or action type), is not routine, so it waits for a person's approval.

``routine_for`` is pure over the decision's ``change`` and the ``Context`` gathered from
the database (``context_of``), so the property tests fuzz exactly what the engine passes to
``governance.service.submit(routine=...)``. The gateway still applies everything else at
L5 (ceilings in policy rules, hard budgets, ``first_spend``, the always-human list).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import AdCampaign, AdDecision
from mos.budget import periods
from mos.budget.models import Budget
from mos.governance import routine as governance_routine

# The optimization engine as the gateway's requester: deterministic code acting for the
# paid media department, never a model.
ENGINE: Final = "optimization.engine@1"
DELEGATED: Final = frozenset({"ads.pause", "ads.budget_change"})
WEEK_PERCENT: Final = 10
WEEK_WINDOW: Final = timedelta(days=7)
# Changes that count in a window: asked for, ran, or ran and judged.
COUNTED: Final = ("requested", "executed", "evaluated")
SOURCE: Final = "optimization_decision"
BUDGET_CANDIDATES: Final = frozenset({"scale_up", "scale_down"})


class EngineDelegations:
    """What the gateway lets the optimization engine ask for (governance ``Delegations``)."""

    def delegated(self, agent_ref: str) -> frozenset[str]:
        return DELEGATED if agent_ref == ENGINE else frozenset()


@dataclass(frozen=True)
class ChannelBudget:
    """A monthly budget of the channel in force today, with its window's length."""

    brand_id: UUID | None
    limit_minor: int
    currency: str
    month_days: int


@dataclass(frozen=True)
class WeekStep:
    """A budget change in the week on a campaign of the channel."""

    at: datetime
    brand_id: UUID
    currency: str
    budget_kind: str
    previous_minor: int
    budget_minor: int


@dataclass(frozen=True)
class Context:
    now: datetime
    brand_id: UUID
    # The campaign's currency.
    currency: str
    day_steps: tuple[governance_routine.BudgetStep, ...] = ()
    week_steps: tuple[WeekStep, ...] = ()
    budgets: tuple[ChannelBudget, ...] = ()


def _int(value: object) -> int | None:
    # bool is an int in Python; it is never an amount.
    return value if type(value) is int else None


def _source_passed(change: Mapping[str, Any], allowed: frozenset[str]) -> bool:
    source = change.get("source")
    if not isinstance(source, Mapping):
        return False
    if source.get("kind") != SOURCE or source.get("gate_passed") is not True:
        return False
    chosen = source.get("chosen")
    if not isinstance(chosen, str) or chosen not in allowed:
        return False
    ref = source.get("optimization_decision_id")
    if not isinstance(ref, str):
        return False
    try:
        UUID(ref)
    except ValueError:
        return False
    return True


def pause_routine(change: Mapping[str, Any]) -> bool:
    """A pause is routine only from a gate-passing optimization decision that chose it."""
    return _source_passed(change, frozenset({"pause"}))


def month_effect(budget_kind: str, previous_minor: int, budget_minor: int, days: int) -> int | None:
    """The most a change can move a month's spend (None: not known)."""
    if days <= 0 or previous_minor <= 0 or budget_minor <= 0:
        return None
    moved = abs(budget_minor - previous_minor)
    if budget_kind == "daily":
        return moved * days
    if budget_kind == "lifetime":
        return moved
    return None


def channel_week_routine(
    budgets: tuple[ChannelBudget, ...], earlier: tuple[WeekStep, ...], new: WeekStep
) -> bool:
    """Whether the week's changes with ``new`` stay within ``WEEK_PERCENT`` of every monthly
    budget of the channel that covers them. Integers only."""
    if not budgets:
        return False
    recent = [s for s in earlier if new.at - WEEK_WINDOW < s.at <= new.at] + [new]
    for b in budgets:
        if b.limit_minor <= 0 or b.month_days <= 0 or b.currency != new.currency:
            return False
        total = 0
        for s in recent:
            if b.brand_id is not None and s.brand_id != b.brand_id:
                continue
            if s.currency != b.currency:
                return False
            effect = month_effect(s.budget_kind, s.previous_minor, s.budget_minor, b.month_days)
            if effect is None:
                return False
            total += effect
        if total * 100 > WEEK_PERCENT * b.limit_minor:
            return False
    return True


def budget_change_routine(change: Mapping[str, Any], ctx: Context) -> bool:
    """A budget change is routine when its source chose a budget change and both limits
    hold (per campaign per 24 hours, per channel's monthly budget per week)."""
    if not _source_passed(change, BUDGET_CANDIDATES):
        return False
    previous, new = _int(change.get("previous_minor")), _int(change.get("budget_minor"))
    kind = change.get("budget_kind")
    if previous is None or new is None or previous <= 0 or new <= 0 or previous == new:
        return False
    if kind not in ("daily", "lifetime") or not isinstance(ctx.currency, str):
        return False
    if not governance_routine.budget_change_routine(ctx.day_steps, previous, new, ctx.now):
        return False
    step = WeekStep(ctx.now, ctx.brand_id, ctx.currency, kind, previous, new)
    return channel_week_routine(ctx.budgets, ctx.week_steps, step)


def routine_for(action_type: str, change: Mapping[str, Any], ctx: Context) -> bool:
    """The routine rule for the engine's action (False for every other action type)."""
    if action_type == "ads.budget_change":
        return budget_change_routine(change, ctx)
    if action_type == "ads.pause":
        return pause_routine(change)
    return False


async def context_of(
    session: AsyncSession, c: AdCampaign, d: AdDecision, now: datetime | None = None
) -> Context:
    """The facts the rules need: the campaign's budget changes in the last 24 hours, the
    channel's monthly budgets in force and every budget change they cover in the week."""
    now = now or datetime.now(UTC)
    rows = (
        await session.execute(
            select(AdDecision, AdCampaign.brand_id, AdCampaign.currency, AdCampaign.budget_kind)
            .join(AdCampaign, AdCampaign.id == AdDecision.ad_campaign_id)
            .where(
                AdDecision.id != d.id,
                AdDecision.kind == "budget_change",
                AdDecision.status.in_(COUNTED),
                AdDecision.requested_at > now - WEEK_WINDOW,
                AdCampaign.channel == c.channel,
            )
            .order_by(AdDecision.requested_at, AdDecision.id)
        )
    ).all()
    day: list[governance_routine.BudgetStep] = []
    week: list[WeekStep] = []
    for e, brand_id, currency, kind in rows:
        previous, new = _int(e.change.get("previous_minor")), _int(e.change.get("budget_minor"))
        if e.requested_at is None or previous is None or new is None:
            # Not known: counted as a change too big to be routine.
            previous, new = 1, 10**15
        week.append(WeekStep(e.requested_at or now, brand_id, currency, kind, previous, new))
        if e.ad_campaign_id == c.id:
            day.append(governance_routine.BudgetStep(e.requested_at or now, previous, new))
    found = await session.scalars(
        select(Budget)
        .where(
            Budget.status == "active",
            Budget.period == "month",
            Budget.channel == c.channel,
            Budget.campaign_id.is_(None),
            or_(Budget.brand_id.is_(None), Budget.brand_id == c.brand_id),
        )
        .order_by(Budget.id)
    )
    budgets = []
    for b in found:
        today = now.astimezone(ZoneInfo(b.time_zone)).date()
        window = periods.containing(b.period, b.starts_on, b.ends_on, today)
        if window is not None:
            budgets.append(ChannelBudget(b.brand_id, b.limit_minor, b.currency, window.days))
    return Context(now, c.brand_id, c.currency, tuple(day), tuple(week), tuple(budgets))


async def of(
    session: AsyncSession, c: AdCampaign, d: AdDecision, action_type: str, now: datetime | None
) -> bool:
    return routine_for(action_type, d.change, await context_of(session, c, d, now))
