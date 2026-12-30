"""Read-only tools about how the brand is doing and how the AI is set up, for the assistant
(``mos.agents.catalog.TOOLS``): ``kpis.results``, ``trends.read``, ``settings.read``,
``approvals.read``, ``schedules.read`` (the brand's scheduled tasks), ``reports.read``
(the results reports they saved, each KPI as the envelope measurement returned) and
``calendar.read`` (what is planned on the content calendar, for the AI team to make).

Each reads through the owning module's public functions under the run's tenant session, for
the run's brand only, and answers JSON in labelled items. Numbers are as the modules state
them: KPI values are computed in code by measurement from the versioned registry (never
stored here, never by a model), a value that cannot be computed is unavailable with its
reason, and money is shown from integer minor units with its currency. Every figure a reply
may quote is written out here (for example a change between two periods, computed in code),
so the reply's numbers guard can find it in what the tools said.

A ``Viewer`` is the person an assistant turn answers: ``approvals.read`` then says whether
the approvals waiting are theirs to decide, ``schedules.read`` which tasks they may manage,
and ``reports.read`` answers only someone who may read results (``analytics.read``, as the
reports' route). Reports are those of the organization's data realm only (demo never mixes
with live). Nothing here writes.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from mos.agent_context import builder
from mos.agents.context import ContextItem, render
from mos.agents.tools import AgentTool, Handler, ToolAnswer, ToolContext
from mos.budget import service as budgets
from mos.core.errors import ProblemError
from mos.core.money import to_decimal
from mos.governance import approvals, autonomy, catalog
from mos.governance import service as governance
from mos.measurement import service as measurement
from mos.measurement.registry import registry as kpi_registry
from mos.objectives import service as objectives
from mos.planning import calendar
from mos.research import service as research
from mos.research import trends
from mos.scheduled_tasks import api as schedules

MAX_TRENDS: Final = 20
MAX_APPROVALS: Final = 20
MAX_TASKS: Final = 30
MAX_REPORTS: Final = 10
MAX_CALENDAR_DAYS: Final = 60
MAX_ENTRIES: Final = 40
# The entries the AI team can still make a post for: no brief started yet.
NOT_STARTED: Final = frozenset({"idea", "planned"})
REPORTS_PERMISSION: Final = "analytics.read"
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


class CalendarArgs(_Args):
    days: int = Field(default=14, ge=1, le=MAX_CALENDAR_DAYS)


class ReportArgs(_Args):
    report_id: UUID | None = None
    limit: int = Field(default=3, ge=1, le=MAX_REPORTS)


def _brand(tc: ToolContext) -> UUID:
    if tc.brand_id is None:
        raise ValueError("brand tools need a brand")
    return tc.brand_id


def _item(scope: str, title: str, body: Any, ref: str | None = None) -> ContextItem:
    return ContextItem(scope, "confirmed", title, json.dumps(body, ensure_ascii=False), ref)


def money(minor: int, currency: str) -> str:
    """An exact amount from minor units with its currency, such as "50000.00 INR"."""
    return f"{to_decimal(minor, currency)} {currency}"


# --- kpis.results ----------------------------------------------------------------------------


def periods(period: Period, today: date) -> tuple[tuple[date, date], tuple[date, date]]:
    """The asked period and the one it is compared with. Last week and last month are whole
    calendar weeks (Monday to Sunday) or months, against the whole one before. This week and
    this month run to today, so they are compared with the same days at the start of the
    week or month before (1 to 17 December against 1 to 17 November), never with a whole
    one; a shorter month before ends at its last day."""
    if period in ("this_week", "last_week"):
        monday = today - timedelta(days=today.weekday())
        if period == "last_week":
            monday -= timedelta(days=7)
            return (monday, monday + timedelta(days=6)), (
                monday - timedelta(days=7),
                monday - timedelta(days=1),
            )
        before = monday - timedelta(days=7)
        return (monday, today), (before, before + (today - monday))
    first = today.replace(day=1)
    before_end = first - timedelta(days=1)
    before_first = before_end.replace(day=1)
    if period == "this_month":
        same_day = before_first + timedelta(days=today.day - 1)
        return (first, today), (before_first, min(same_day, before_end))
    end = before_end
    before_end = before_first - timedelta(days=1)
    return (before_first, end), (before_end.replace(day=1), before_end)


def compared(period: Period, asked: tuple[date, date], before: tuple[date, date]) -> str:
    """In plain words, what the change compares."""
    if period in ("last_week", "last_month"):
        unit = "week" if period == "last_week" else "month"
        return f"The whole {unit} against the whole {unit} before."
    unit = "week" if period == "this_week" else "month"
    n, m = (asked[1] - asked[0]).days + 1, (before[1] - before[0]).days + 1
    return (
        f"This {unit} is not over: its first {n} days against the first {m} days of the "
        f"{unit} before, not the whole {unit}."
    )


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
    asked, before = periods(args.period, await builder.brand_today(tc.session, brand))
    found: list[dict[str, Any]] = []
    values: list[str | None] = []
    for start, end in (asked, before):
        try:
            total = await measurement.kpi_total(
                tc.session,
                brand,
                kpi_key=kpi.key,
                period_start=start,
                period_end=end,
                channel=args.channel,
                realm=realm,
            )
        except ProblemError as exc:
            return f"The KPI cannot be computed here: {exc.title}"
        value = total.value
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
                "days_with_data": total.days_with_data,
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
        "compared": compared(args.period, asked, before),
    }
    ref = f"kpi:{kpi.key}@{kpi.version}"
    return ToolAnswer(render([_item("performance_history", kpi.name, body, ref)]), (ref,))


# --- trends.read ----------------------------------------------------------------------------


async def _trends(tc: ToolContext, args: TrendArgs) -> str | ToolAnswer:
    found = await trends.signals(tc.session, _brand(tc), status="new", limit=args.limit)
    if not found:
        return NOTHING
    # The numbers are measured (confirmed); the term itself is a query anyone can type into
    # a search engine, so it and the sentence quoting it go in an untrusted item of its own,
    # as research.source.read frames the same report.
    items: list[ContextItem] = []
    for t in found:
        ref = f"trend:{t.id}"
        items.append(
            _item(
                "research",
                f"Trend signal ({t.kind})",
                {
                    "trend_id": str(t.id),
                    "kind": t.kind,
                    "current": [str(t.current_start), str(t.current_end), t.current_value],
                    "previous": [str(t.previous_start), str(t.previous_end), t.previous_value],
                    "growth_percent": trends.percent(t.growth) if t.growth is not None else None,
                    "growth_reason": t.growth_reason,
                    "provisional": t.provisional,
                    "data_realm": t.data_realm,
                },
                ref,
            )
        )
        items.append(
            ContextItem(
                "research",
                "untrusted",
                "Search term typed by the public (for the trend signal above)",
                json.dumps({"term": t.term, "evidence": trends.sentence(t)}, ensure_ascii=False),
                ref,
            )
        )
    return ToolAnswer(render(items), tuple(dict.fromkeys(i.ref for i in items if i.ref)))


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
            # What a level can be set for (the chat's autonomy.set takes one of them).
            "can_be_set_for": {
                "kinds_of_work": list(catalog.DEPARTMENTS),
                "actions": sorted(catalog.ACTION_TYPES),
            },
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


# --- schedules.read -------------------------------------------------------------------------


def _at(instant: datetime | None, timezone: str) -> str | None:
    return instant.astimezone(ZoneInfo(timezone)).isoformat() if instant else None


def _task(task: schedules.ScheduledTask, last: schedules.ScheduledTaskRun | None) -> dict[str, Any]:
    kind = schedules.kind_of(task.kind)
    return {
        "task_id": str(task.id),
        "kind": task.kind,
        "what": kind.name,
        "title": task.title,
        "when": schedules.schedule_text(task),
        "status": task.status,
        "paused_reason": task.paused_reason,
        "next_run": _at(task.next_run_at, task.timezone) if task.status == "active" else None,
        "details": task.params,
        "data_realm": task.data_realm,
        "last_run": None
        if last is None
        else {
            "due": _at(last.scheduled_for, task.timezone),
            "status": last.status,
            "result": last.result,
            "reason": last.reason,
            "report_id": str(last.result_ref_id)
            if last.result_ref_type == "results_report"
            else None,
        },
    }


def _schedules(viewer: Viewer | None) -> Handler:
    async def run(tc: ToolContext, args: NoArgs) -> str | ToolAnswer:
        brand = _brand(tc)
        found = await schedules.list_tasks(tc.session, brand, limit=MAX_TASKS)
        if not found:
            return "This brand has no scheduled tasks."
        items = []
        for task in found:
            runs = await schedules.runs_of(tc.session, task.id, limit=1)
            body = _task(task, runs[0] if runs else None)
            if viewer is not None:
                permission = schedules.kind_of(task.kind).permission
                body["this_person_can_manage"] = permission in viewer.permissions
            items.append(_item("scheduled_tasks", task.title, body, f"scheduled_task:{task.id}"))
        return ToolAnswer(render(items), tuple(i.ref for i in items if i.ref))

    return run


# --- goals.read -----------------------------------------------------------------------------


async def _goals(tc: ToolContext, args: NoArgs) -> str | ToolAnswer:
    """The brand's active goals (what a month plan leads with), each with its objective_id."""
    found = await objectives.active_objectives(tc.session, _brand(tc))
    if not found:
        return "The business has no active goals yet."
    items = [
        _item(
            "business_goals",
            g.name,
            {
                "objective_id": str(g.id),
                "name": g.name,
                "kind": g.category,
                "from": g.timeframe_start.isoformat(),
                "to": g.timeframe_end.isoformat(),
            },
            f"objective:{g.id}",
        )
        for g in found
    ]
    return ToolAnswer(render(items), tuple(i.ref for i in items if i.ref))


# --- calendar.read --------------------------------------------------------------------------


async def _calendar(tc: ToolContext, args: CalendarArgs) -> str | ToolAnswer:
    """The brand's calendar from today for ``days`` days (cancelled entries left out), each
    with its entry_id, its day and time as planned, channel, format, topic and status, and
    whether the AI team can still be asked to make its post (no brief started)."""
    brand = _brand(tc)
    today = datetime.now(UTC).date()
    found = await calendar.entries(
        tc.session,
        brand,
        start=today,
        end=today + timedelta(days=args.days),
        statuses=("idea", "planned", "in_production", "ready"),
        limit=MAX_ENTRIES,
    )
    if not found:
        return "Nothing is planned on the calendar for those days."
    items = [
        _item(
            "content_calendar",
            e.topic,
            {
                "entry_id": str(e.id),
                "when": calendar.local_of(e).isoformat(),
                "channel": e.channel,
                "format": e.format,
                "topic": e.topic,
                "status": e.status,
                "ai_team_can_make_it": e.status in NOT_STARTED,
            },
            f"calendar_entry:{e.id}",
        )
        for e in found
    ]
    return ToolAnswer(render(items), tuple(i.ref for i in items if i.ref))


# --- reports.read ---------------------------------------------------------------------------


def _report_kpi(value: dict[str, Any]) -> dict[str, Any]:
    kpi = kpi_registry().get(str(value.get("kpi")))
    raw = value.get("value")
    return {
        "kpi": value.get("kpi"),
        "name": kpi.name if kpi else value.get("kpi"),
        "status": value.get("status"),
        "value": raw,
        "shown": _shown(raw, kpi.decimals) if kpi and raw is not None else raw,
        "unit": value.get("unit"),
        "currency": value.get("currency"),
        "classification": value.get("classification"),
        "reason": value.get("reason"),
        "provisional": value.get("provisional"),
        "calculation_id": value.get("calculation_id"),
    }


def _report(report: schedules.ResultsReport) -> ContextItem:
    body = {
        "report_id": str(report.id),
        "task_id": str(report.task_id),
        "title": report.title,
        "period": report.period,
        "from": report.period_start.isoformat(),
        "to": report.period_end.isoformat(),
        "timezone": report.timezone,
        "summary": report.summary,
        "provisional": report.provisional,
        "data_realm": report.data_realm,
        "saved_at": report.created_at.isoformat(),
        "kpis": [_report_kpi(v) for v in report.kpi_values],
    }
    return _item("performance_history", report.title, body, f"report:{report.id}")


def _reports(viewer: Viewer | None) -> Handler:
    async def run(tc: ToolContext, args: ReportArgs) -> str | ToolAnswer:
        if viewer is not None and REPORTS_PERMISSION not in viewer.permissions:
            return "Results reports need the analytics.read permission, which this person lacks."
        brand = _brand(tc)
        realm = await research.org_realm(tc.session, tc.ctx)
        if args.report_id is not None:
            try:
                one = await schedules.get_report(tc.session, brand, args.report_id)
            except ProblemError:
                return "No results report with that id for this brand."
            found = [one] if one.data_realm == realm else []
        else:
            found = await schedules.list_reports(tc.session, brand, realm=realm, limit=args.limit)
        if not found:
            return "No results reports have been saved for this brand yet."
        items = [_report(r) for r in found]
        return ToolAnswer(render(items), tuple(i.ref for i in items if i.ref))

    return run


def tools(viewer: Viewer | None = None) -> dict[str, AgentTool]:
    return {
        "kpis.results": AgentTool("kpis.results", ResultsArgs, _results),
        "trends.read": AgentTool("trends.read", TrendArgs, _trends),
        "settings.read": AgentTool("settings.read", NoArgs, _settings),
        "approvals.read": AgentTool("approvals.read", NoArgs, _approvals(viewer)),
        "schedules.read": AgentTool("schedules.read", NoArgs, _schedules(viewer)),
        "reports.read": AgentTool("reports.read", ReportArgs, _reports(viewer)),
        "calendar.read": AgentTool("calendar.read", CalendarArgs, _calendar),
        "goals.read": AgentTool("goals.read", NoArgs, _goals),
    }
