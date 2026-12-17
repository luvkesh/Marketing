"""Read-only tools about how the brand is doing and how the AI is set up, for the assistant
(``mos.agents.catalog.TOOLS``): ``kpis.results``, ``trends.read``, ``settings.read`` and
``approvals.read``.

Each reads through the owning module's public functions under the run's tenant session, for
the run's brand only, and answers JSON in labelled items. Numbers are as the modules state
them: KPI values are computed in code by measurement from the versioned registry (never
stored here, never by a model), a value that cannot be computed is unavailable with its
reason, and money is shown from integer minor units with its currency. Every figure a reply
may quote is written out here (for example a change between two periods, computed in code),
so the reply's numbers guard can find it in what the tools said.

A ``Viewer`` is the person an assistant turn answers: ``approvals.read`` then says whether
the approvals waiting are theirs to decide. Nothing here writes.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from mos.agents.context import ContextItem, render
from mos.agents.tools import AgentTool, Handler, ToolAnswer, ToolContext
from mos.budget import service as budgets
from mos.core.errors import ProblemError
from mos.core.money import to_decimal
from mos.governance import approvals, autonomy
from mos.governance import service as governance
from mos.measurement import service as measurement
from mos.measurement.registry import registry as kpi_registry
from mos.research import service as research
from mos.research import trends

MAX_TRENDS: Final = 20
MAX_APPROVALS: Final = 20
NOTHING: Final = "Nothing found."
# What each autonomy level lets the AI do, in plain words (AUTONOMY_POLICY.md §1).
BEHAVIOUR_WORDS: Final[dict[str, str]] = {
    "advisory": "only suggests; people do everything",
    "prepare": "prepares the work; a person carries it out",
    "approval": "asks a person before each action",
    "routine": "does routine work on its own, asks for the rest",
    "autonomous": "acts on its own within the rules and budgets",
}
Period = Literal["this_week", "last_week", "this_month", "last_month"]


@dataclass(frozen=True)
class Viewer:
    """The person an assistant turn answers."""

    user_id: UUID
    role: str | None
    permissions: frozenset[str]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResultsArgs(_Args):
    kpi: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    period: Period = "last_month"
    channel: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9_.:-]+$")


class TrendArgs(_Args):
    limit: int = Field(default=10, ge=1, le=MAX_TRENDS)


class NoArgs(_Args):
    pass


def _brand(tc: ToolContext) -> UUID:
    if tc.brand_id is None:
        raise ValueError("brand tools need a brand")
    return tc.brand_id


def _today() -> date:
    return datetime.now(UTC).date()


def _item(scope: str, title: str, body: Any, ref: str | None = None) -> ContextItem:
    return ContextItem(scope, "confirmed", title, json.dumps(body, ensure_ascii=False), ref)


def money(minor: int, currency: str) -> str:
    """An exact amount from minor units with its currency, such as "50000.00 INR"."""
    return f"{to_decimal(minor, currency)} {currency}"


# --- kpis.results ----------------------------------------------------------------------------


def periods(period: Period, today: date) -> tuple[tuple[date, date], tuple[date, date]]:
    """The asked period and the one before it, as whole calendar weeks (Monday to Sunday)
    or months. This week and this month end today."""
    if period in ("this_week", "last_week"):
        monday = today - timedelta(days=today.weekday())
        if period == "last_week":
            monday -= timedelta(days=7)
        end = today if period == "this_week" else monday + timedelta(days=6)
        return (monday, end), (monday - timedelta(days=7), monday - timedelta(days=1))
    first = today.replace(day=1)
    if period == "last_month":
        first = (first - timedelta(days=1)).replace(day=1)
    end = today if period == "this_month" else (first + timedelta(days=32)).replace(day=1)
    if period == "last_month":
        end -= timedelta(days=1)
    before_end = first - timedelta(days=1)
    return (first, end), (before_end.replace(day=1), before_end)


def _shown(value: str | None, decimals: int) -> str | None:
    if value is None:
        return None
    exact = Decimal(value)
    return str(exact.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_EVEN))


def _change(current: str | None, previous: str | None) -> dict[str, Any]:
    """(current - previous) / previous in percent, one decimal, in code; unavailable with
    the reason otherwise (missing is not zero)."""
    if current is None or previous is None:
        return {"status": "unavailable", "reason": "a period has no value"}
    before = Decimal(previous)
    if before == 0:
        return {"status": "unavailable", "reason": "the period before is zero"}
    change = (Decimal(current) - before) / before * 100
    rounded = change.quantize(Decimal("0.1"), rounding=ROUND_HALF_EVEN)
    return {"status": "ok", "percent": str(rounded), "classification": "calculated"}


async def _results(tc: ToolContext, args: ResultsArgs) -> str | ToolAnswer:
    kpi = kpi_registry().get(args.kpi)
    if kpi is None:
        return f"No KPI {args.kpi!r}. Read kpis.read for the keys."
    brand = _brand(tc)
    realm = await research.org_realm(tc.session, tc.ctx)
    asked, before = periods(args.period, _today())
    found: list[dict[str, Any]] = []
    values: list[str | None] = []
    for start, end in (asked, before):
        granularity: Literal["week", "month"] = "week" if "week" in args.period else "month"
        try:
            series = await measurement.kpi_series(
                tc.session,
                brand,
                kpi_key=kpi.key,
                granularity=granularity,
                period_start=start,
                period_end=end,
                channel=args.channel,
                realm=realm,
            )
        except ProblemError as exc:
            return f"The KPI cannot be computed here: {exc.title}"
        point = series.points[0]
        value = point.value
        values.append(value.value)
        found.append(
            {
                "period": [start.isoformat(), end.isoformat()],
                "status": value.status,
                "value": value.value,
                "shown": _shown(value.value, kpi.decimals),
                "currency": value.currency,
                "classification": value.classification,
                "reason": value.reason,
                "provisional": value.provisional,
                "days_with_data": point.days_with_data,
            }
        )
    body = {
        "kpi": kpi.key,
        "name": kpi.name,
        "unit": kpi.unit,
        "direction": kpi.direction,
        "channel": args.channel,
        "data_realm": realm,
        "period": args.period,
        "current": found[0],
        "previous": found[1],
        "change_from_previous": _change(values[0], values[1]),
    }
    ref = f"kpi:{kpi.key}@{kpi.version}"
    return ToolAnswer(render([_item("performance_history", kpi.name, body, ref)]), (ref,))


# --- trends.read ----------------------------------------------------------------------------


async def _trends(tc: ToolContext, args: TrendArgs) -> str | ToolAnswer:
    found = await trends.signals(tc.session, _brand(tc), status="new", limit=args.limit)
    if not found:
        return NOTHING
    items = [
        _item(
            "research",
            t.term,
            {
                "trend_id": str(t.id),
                "kind": t.kind,
                "evidence": trends.sentence(t),
                "growth_percent": trends.percent(t.growth) if t.growth is not None else None,
                "growth_reason": t.growth_reason,
                "provisional": t.provisional,
                "data_realm": t.data_realm,
            },
            f"trend:{t.id}",
        )
        for t in found
    ]
    return ToolAnswer(render(items), tuple(i.ref for i in items if i.ref))


# --- settings.read --------------------------------------------------------------------------


async def _settings(tc: ToolContext, args: NoArgs) -> str:
    brand = _brand(tc)
    platform = await governance.global_pause(tc.session)
    pauses = [
        {
            "scope": p.scope_type,
            "scope_key": p.scope_key,
            "reason": p.reason,
            "since": p.activated_at.isoformat(),
        }
        for p in await governance.active_pauses(tc.session)
        if p.brand_id in (None, brand)
    ]
    levels = [
        {
            "department": s.department or "any",
            "channel": s.channel or "any",
            "action_type": s.action_type or "any",
            "for_this_brand_only": s.brand_id is not None,
            "level": s.level,
        }
        for s in await governance.current_autonomy(tc.session)
        if s.brand_id in (None, brand)
    ]
    budget_rows = await budgets.listed(tc.session, tc.ctx, brand_id=brand)
    body = {
        "paused": bool(pauses) or platform is not None,
        "paused_by_platform": platform is not None,
        "pause_switches_on": pauses,
        "autonomy": {
            "default_level": governance.DEFAULT_LEVEL,
            "levels": {
                str(n): BEHAVIOUR_WORDS[b] for n, b in enumerate(autonomy.BEHAVIOURS, start=1)
            },
            "settings": levels,
        },
        "budgets": [
            {
                "budget_id": str(b.id),
                "name": b.name,
                "limit": money(b.limit_minor, b.currency),
                "period": b.period,
                "starts_on": b.starts_on.isoformat(),
                "ends_on": b.ends_on.isoformat() if b.ends_on else None,
                "hard": b.hard,
                "for": "this brand" if b.brand_id else "every brand",
                "channel": b.channel,
            }
            for b in budget_rows
        ],
    }
    return render([_item("governance_settings", "How the AI is set up", body)])


# --- approvals.read -------------------------------------------------------------------------


def _approvals(viewer: Viewer | None) -> Handler:
    async def run(tc: ToolContext, args: NoArgs) -> str:
        found = await approvals.waiting(
            tc.session, _brand(tc), datetime.now(UTC), limit=MAX_APPROVALS
        )
        body: dict[str, Any] = {
            "waiting": found.total,
            "decided_by": "people with the approvals.decide permission",
            "approvals": [
                {
                    "approval_id": str(a.id),
                    "action": r.action_type,
                    "channel": r.channel,
                    "asked_by": r.requester_type,
                    "asked_at": a.created_at.isoformat(),
                    "expires_at": a.expires_at.isoformat(),
                }
                for a, r in found.first
            ],
        }
        if viewer is not None:
            body["this_person_can_decide"] = approvals.REQUIRED_PERMISSION in viewer.permissions
        return render([_item("governance_settings", "Approvals waiting", body)])

    return run


def tools(viewer: Viewer | None = None) -> dict[str, AgentTool]:
    return {
        "kpis.results": AgentTool("kpis.results", ResultsArgs, _results),
        "trends.read": AgentTool("trends.read", TrendArgs, _trends),
        "settings.read": AgentTool("settings.read", NoArgs, _settings),
        "approvals.read": AgentTool("approvals.read", NoArgs, _approvals(viewer)),
    }
