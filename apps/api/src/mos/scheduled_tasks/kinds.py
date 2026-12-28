"""The catalogue of scheduled task kinds (v1). Each calls existing services only, as the
person the task runs as. Only ``approval_digest`` and ``daily_grow`` have an external side
effect, and they ask the Action Gateway for it:

- ``results_report``: a saved summary of the brand's KPIs for the last whole week or month,
  each computed by measurement (``measurement.service.calculate_kpi``, the same function as
  ``POST .../measurement/calculations``) and kept as the envelope it returned;
- ``trend_check``: the brand's rising and emerging Search Console searches
  (``research.trends.detect``, as ``POST .../trends/detect``);
- ``research_question``: the same question for the market researcher every period
  (``research.questions.ask``, as ``POST .../questions``);
- ``weekly_review``: last week's marketing review, facts and the top three actions
  (``marketing_review.make``, as ``POST .../weekly-reviews``); once per brand and week;
- ``ai_search_check``: asks the AI assistants the brand's questions and reads whether they
  name the business (``ai_search.start_check``, as ``POST .../ai-search-checks``); a live
  check is finished by the connector worker. Best weekly.
- ``approval_digest``: the person's own daily email of what waits for their approval
  (``notices.digest.queue``, backlog I.1.3): made only when something waits, once a day, and
  sent only if the gateway allows ``email.approval_digest``; the connector worker sends it.
- ``daily_grow``: the person's own morning email of The Daily Grow, the brand's page of
  yesterday's numbers and what to do today (``notices.daily_grow.queue``): once a day, sent
  only if the gateway allows ``email.daily_grow``; the connector worker sends it.

Each kind names the permission that its manual route needs; creating, changing or running a
task of that kind needs it, and the person it runs as must still have it when it runs. It
also names the department whose pause stops it. Syncing a connected account is not a kind:
accounts already sync on their own schedule (``AccountSync``), and syncing one on request is
composed in the sync route rather than one service function.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ai_search import service as ai_search
from mos.audit import service as audit
from mos.core.config import get_settings
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.marketing_review import service as marketing_review
from mos.measurement import service as measurement
from mos.measurement.models import DataSource
from mos.measurement.registry import registry
from mos.measurement.values import MetricValue
from mos.notices import daily_grow as daily_grow_notices
from mos.notices import digest as approval_digests
from mos.objectives import service as objectives
from mos.objectives.models import BusinessObjective
from mos.research import questions, trends
from mos.scheduled_tasks import cadence
from mos.scheduled_tasks.models import ResultsReport, ScheduledTask, ScheduledTaskRun

KindKey = Literal[
    "results_report",
    "trend_check",
    "research_question",
    "weekly_review",
    "ai_search_check",
    "approval_digest",
    "daily_grow",
]
# The weekly review's rule (mos.orchestration.weekly_review): the KPIs the brand's
# objectives target, else these.
DEFAULT_KPIS: Final = ("impressions", "er_impressions", "engaged_sessions")
MAX_KPIS: Final = 12
REPORT_SAVED: Final = "scheduled_task.report_saved"

KpiKey = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")]


@dataclass(frozen=True)
class RunContext:
    session: AsyncSession
    # The person the task runs as, with their permissions now.
    ctx: OrgContext
    task: ScheduledTask
    run: ScheduledTaskRun
    # The day the run was due, in the task's time zone.
    today: date


@dataclass(frozen=True)
class Outcome:
    result: str
    ref_type: str | None = None
    ref_id: UUID | None = None
    data: dict[str, Any] = field(default_factory=dict)


# --- parameters ------------------------------------------------------------------------


class ResultsReportParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kpis: list[KpiKey] = Field(
        default_factory=list,
        max_length=MAX_KPIS,
        description=(
            "KPI keys from the registry. Empty: the KPIs the brand's active objectives target "
            "when it runs, else impressions, engagement rate and engaged sessions."
        ),
    )
    period: cadence.ReportPeriod | None = Field(
        default=None,
        description="The whole week or month before the run. Empty: month for a monthly task, "
        "else week.",
    )

    @field_validator("kpis")
    @classmethod
    def _known(cls, kpis: list[str]) -> list[str]:
        if len(set(kpis)) != len(kpis):
            raise ValueError("each KPI once")
        unknown = [k for k in kpis if k not in registry()]
        if unknown:
            raise ValueError(f"unknown KPI: {', '.join(unknown)}")
        return kpis


class TrendCheckParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data_source_id: UUID | None = Field(
        default=None, description="Use one source when several report the brand's searches."
    )


class WeeklyReviewParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DailyGrowParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AiSearchCheckParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApprovalDigestParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Where it goes: the address the person signs in with, or the WhatsApp number they
    # gave for their own notices (backlog I.1.4).
    channel: Literal["email", "whatsapp"] = "email"


class ResearchQuestionParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=500)

    @field_validator("question")
    @classmethod
    def _plain(cls, question: str) -> str:
        text = " ".join(question.split())
        if len(text) < 3:
            raise ValueError("a question has 3 to 500 characters")
        return text


# --- the kinds -------------------------------------------------------------------------


@dataclass(frozen=True)
class Kind:
    key: KindKey
    name: str
    description: str
    # The permission the manual route for the same work needs.
    permission: str
    # The governance department whose pause stops it (mos.governance.catalog).
    department: str
    params: type[BaseModel]
    title: Callable[[BaseModel, str], str]
    run: Callable[[RunContext], Awaitable[Outcome]]
    # Checks against the brand's data when a task is created (beyond the parameter model).
    check: Callable[[AsyncSession, UUID, BaseModel], Awaitable[None]] | None = None
    # Refusals that mean "nothing to do this time": the run is skipped, not failed.
    nothing_to_do: frozenset[str] = frozenset()
    # What pausing, resuming, running or removing a task that SOMEONE ELSE made needs, on top
    # of ``permission``. Set for kinds that anyone who may read can set up for themselves (a
    # read permission is no right to stop a colleague's task) and for a person's own notice
    # (the approval digest). None: ``permission`` is enough.
    others: str | None = None
    # Whether the chat assistant may set it up for the person (an assistant action
    # ``schedule.<key>``). False: it is turned on from its own page only.
    by_chat: bool = True
    # Whether this deployment can do it at all (None: always). A kind that is not available
    # cannot be set up, and no page offers it.
    available: Callable[[], bool] | None = None
    # One per person and brand (a person's own notice): a second one is refused.
    one_each: bool = False


def _numbers(n: int) -> str:
    return f"{n} number" if n == 1 else f"{n} numbers"


def _days(start: date, end: date) -> str:
    return f"{start.day} {start:%B %Y} to {end.day} {end:%B %Y}"


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


async def _objective_kpis(session: AsyncSession, brand_id: UUID) -> list[str]:
    ids = list(
        await session.scalars(
            select(BusinessObjective.id).where(
                BusinessObjective.brand_id == brand_id, BusinessObjective.status == "active"
            )
        )
    )
    targets = await objectives.targets_for(session, ids)
    return sorted({t.kpi_key for found in targets.values() for t in found})


def _report_period(task: ScheduledTask, params: ResultsReportParams) -> cadence.ReportPeriod:
    if params.period is not None:
        return params.period
    return "month" if task.cadence == "monthly" else "week"


def _results_title(params: BaseModel, cadence_name: str) -> str:
    assert isinstance(params, ResultsReportParams)  # noqa: S101 (the kind's own model)
    period = params.period or ("month" if cadence_name == "monthly" else "week")
    return f"{'Monthly' if period == 'month' else 'Weekly'} results report"


async def _results_report(rc: RunContext) -> Outcome:
    params = ResultsReportParams.model_validate(rc.task.params)
    period = _report_period(rc.task, params)
    start, end = cadence.last_full_period(period, rc.today)
    wanted = params.kpis or await _objective_kpis(rc.session, rc.task.brand_id) or DEFAULT_KPIS
    keys = [k for k in wanted if k in registry()]
    left_out = [k for k in wanted if k not in registry()]
    values: list[MetricValue] = []
    for key in keys:
        _, value = await measurement.calculate_kpi(
            rc.session,
            rc.ctx,
            rc.task.brand_id,
            kpi_key=key,
            period_start=start,
            period_end=end,
            realm=rc.task.data_realm,
        )
        values.append(value)
    available = sum(1 for v in values if v.status == "ok")
    summary = (
        f"Results for {_days(start, end)}: {_numbers(len(values))}, {available} with a value, "
        f"{len(values) - available} unavailable."
    )
    if left_out:
        summary += f" Not known, so left out: {', '.join(left_out)}."
    report = ResultsReport(
        organization_id=rc.task.organization_id,
        brand_id=rc.task.brand_id,
        task_id=rc.task.id,
        run_id=rc.run.id,
        title=rc.task.title,
        period=period,
        period_start=start,
        period_end=end,
        timezone=rc.task.timezone,
        kpi_keys=keys,
        kpi_values=[v.model_dump(mode="json") for v in values],
        provisional=any(v.provisional for v in values),
        summary=summary[:500],
        data_realm=rc.task.data_realm,
        created_by=rc.run.as_user_id,
    )
    rc.session.add(report)
    await rc.session.flush()
    data = {
        "task_id": str(rc.task.id),
        "run_id": str(rc.run.id),
        "period": [start.isoformat(), end.isoformat()],
        "kpis": len(keys),
        "unavailable": len(values) - available,
        "realm": rc.task.data_realm,
    }
    await audit.record(rc.session, rc.ctx, REPORT_SAVED, "results_report", report.id, data)
    return Outcome(
        f"Saved the results report for {_days(start, end)} ({_numbers(len(values))}, "
        f"{len(values) - available} unavailable).",
        "results_report",
        report.id,
        {"kpis": keys, "left_out": left_out, "available": available},
    )


async def _check_source(session: AsyncSession, brand_id: UUID, params: BaseModel) -> None:
    assert isinstance(params, TrendCheckParams)  # noqa: S101 (the kind's own model)
    if params.data_source_id is None:
        return
    source = await session.get(DataSource, params.data_source_id)
    if source is None or source.brand_id != brand_id:
        raise ProblemError(422, "source_not_found", "unknown data source for this brand")


async def _trend_check(rc: RunContext) -> Outcome:
    params = TrendCheckParams.model_validate(rc.task.params)
    found = await trends.detect(
        rc.session,
        rc.ctx,
        rc.task.brand_id,
        today=datetime.now(UTC).date(),
        realm=rc.task.data_realm,
        data_source_id=params.data_source_id,
    )
    c = found.comparison
    rising = sum(1 for s in found.created if s.kind == "rising")
    emerging = len(found.created) - rising
    return Outcome(
        f"Checked the brand's searches from {_days(c.previous.start, c.current.end)}: "
        f"{len(found.created)} new trends ({rising} rising, {emerging} emerging), "
        f"{found.unchanged} found before.",
        data={
            "data_source_id": str(c.data_source_id),
            "window": [c.current.start.isoformat(), c.current.end.isoformat()],
            "trend_ids": [str(s.id) for s in found.created],
            "unchanged": found.unchanged,
            "considered": c.considered,
        },
    )


async def _research_question(rc: RunContext) -> Outcome:
    params = ResearchQuestionParams.model_validate(rc.task.params)
    row = await questions.ask(rc.session, rc.ctx, rc.task.brand_id, question=params.question)
    return Outcome(
        f"Asked the AI researcher: “{row.question}”. Its findings wait in Research for "
        "a person to accept.",
        "research_question",
        row.id,
        {"sources": len(row.source_ids)},
    )


async def _weekly_review(rc: RunContext) -> Outcome:
    row, outcome = await marketing_review.make(
        rc.session, rc.ctx, rc.task.brand_id, realm=rc.task.data_realm, today=rc.today
    )
    assert row is not None  # noqa: S101 - create is on
    # The week before may have had late numbers since its review (estimates settled, orders
    # imported later): it is made again when they changed it, never made new.
    earlier, again = await marketing_review.make(
        rc.session,
        rc.ctx,
        rc.task.brand_id,
        realm=rc.task.data_realm,
        today=rc.today - timedelta(days=7),
        create=False,
    )
    week = _days(row.week_start, row.week_end)
    actions = [str(a["title"]) for a in row.actions]
    if outcome == "kept":
        result = f"The weekly review for {week} was already made."
    elif outcome == "remade":
        result = f"Made the weekly review for {week} again: late numbers changed it."
    elif actions:
        result = f"Made the weekly review for {week}. Top actions: {'; '.join(actions)}."
    else:
        result = f"Made the weekly review for {week}. Nothing needs doing first."
    if earlier is not None and again == "remade":
        result += (
            f" The review for {_days(earlier.week_start, earlier.week_end)} was made again:"
            " late numbers changed it."
        )
    return Outcome(
        result[:500],
        "marketing_review",
        row.id,
        {
            "created": outcome == "made",
            "remade": outcome == "remade",
            "earlier_remade": again == "remade",
            "facts": len(row.facts),
            "actions": [a["key"] for a in row.actions],
        },
    )


async def _ai_search_check(rc: RunContext) -> Outcome:
    check = await ai_search.start_check(
        rc.session,
        rc.ctx,
        rc.task.brand_id,
        realm=rc.task.data_realm,
        keys=ai_search.keys_from(get_settings()),
    )
    rows = await ai_search.answers(rc.session, [check.id])
    waiting = sum(1 for r in rows if r.status == "waiting")
    every = ai_search.tallies(rows)[0]
    if waiting:
        result = (
            f"Asked the AI assistants {waiting} questions; the answers arrive on AI search "
            "over the next minutes."
        )
    elif every.answered:
        result = (
            f"Asked the AI assistants: {every.named} of {every.answered} sampled answers "
            "named the business."
        )
    else:
        result = "Asked the AI assistants, but none answered this time."
    return Outcome(
        result,
        "ai_search_check",
        check.id,
        {"asked": every.asked, "waiting": waiting, "answered": every.answered},
    )


def can_send(channel: str) -> bool:
    """Whether this deployment has a sender for its own notices on a channel: the address
    (``MOS_NOTICE_EMAIL_FROM``) or the WhatsApp number (``MOS_NOTICE_WHATSAPP_*``) set in
    staging and production; local and CI record them."""
    settings = get_settings()
    if settings.environment not in {"staging", "production"}:
        return True
    found = settings.notice_whatsapp if channel == "whatsapp" else settings.notice_sender
    return found is not None


def _can_send_notices() -> bool:
    return can_send("email") or can_send("whatsapp")


async def _digest_channel(_session: AsyncSession, _brand_id: UUID, params: BaseModel) -> None:
    assert isinstance(params, ApprovalDigestParams)  # noqa: S101 (the kind's own model)
    if not can_send(params.channel):
        raise ProblemError(409, "kind_not_set_up", "this is not set up in this deployment yet")


def available(kind: Kind) -> bool:
    return kind.available is None or kind.available()


async def _approval_digest(rc: RunContext) -> Outcome:
    params = ApprovalDigestParams.model_validate(rc.task.params)
    row = await approval_digests.queue(
        rc.session,
        rc.ctx,
        rc.task.brand_id,
        day=rc.today,
        web_url=get_settings().web_base,
        channel=params.channel,
    )
    noun = "request" if row.request_count == 1 else "requests"
    where = (
        "your WhatsApp number"
        if row.channel == "whatsapp"
        else "the email address you sign in with"
    )
    return Outcome(
        f"Made your approval digest: {row.request_count} {noun} waiting. It goes to {where}.",
        "approval_digest",
        row.id,
        {"requests": row.request_count, "channel": row.channel},
    )


def _can_email() -> bool:
    return can_send("email")


async def _daily_grow(rc: RunContext) -> Outcome:
    row = await daily_grow_notices.queue(
        rc.session, rc.ctx, rc.task.brand_id, web_url=get_settings().web_base
    )
    return Outcome(
        "Made this morning's Daily Grow. It goes to the email address you sign in with.",
        "daily_grow_notice",
        row.id,
        {"day": row.day.isoformat()},
    )


def _digest_title(params: BaseModel, _cadence: str) -> str:
    assert isinstance(params, ApprovalDigestParams)  # noqa: S101 (the kind's own model)
    return (
        "Approval digest on WhatsApp"
        if params.channel == "whatsapp"
        else ("Approval digest by email")
    )


def _question_title(params: BaseModel, _cadence: str) -> str:
    assert isinstance(params, ResearchQuestionParams)  # noqa: S101 (the kind's own model)
    return f"Research: {params.question}"[:200]


CATALOGUE: Final[dict[str, Kind]] = {
    k.key: k
    for k in (
        Kind(
            key="results_report",
            name="Results report",
            description="A saved summary of the brand's main numbers for the last whole week or "
            "month.",
            permission="analytics.read",
            others="reports.write",
            department="analytics",
            params=ResultsReportParams,
            title=_results_title,
            run=_results_report,
        ),
        Kind(
            key="trend_check",
            name="Trend check",
            description="Looks for rising and emerging searches in the brand's Search Console "
            "numbers.",
            permission="knowledge.write",
            department="research",
            params=TrendCheckParams,
            title=lambda _p, _c: "Trend check",
            run=_trend_check,
            check=_check_source,
            nothing_to_do=frozenset({"no_query_data", "not_enough_days"}),
        ),
        Kind(
            key="research_question",
            name="Research question",
            description="Asks the AI researcher the same question every period.",
            permission="knowledge.write",
            department="research",
            params=ResearchQuestionParams,
            title=_question_title,
            run=_research_question,
            nothing_to_do=frozenset({"too_many_questions"}),
        ),
        Kind(
            key="weekly_review",
            name="Weekly review",
            description="Last week's numbers against the week before and the top three things "
            "to do. Best set for Monday morning.",
            permission="analytics.read",
            others="reports.write",
            department="analytics",
            params=WeeklyReviewParams,
            title=lambda _p, _c: "Weekly marketing review",
            run=_weekly_review,
        ),
        Kind(
            key="ai_search_check",
            name="AI search check",
            description="Asks ChatGPT, Gemini, Perplexity, Claude and DeepSeek the questions your "
            "customers ask, and reads whether they name the business. Sampled answers. Best "
            "weekly.",
            permission="knowledge.write",
            department="research",
            params=AiSearchCheckParams,
            title=lambda _p, _c: "AI search check",
            run=_ai_search_check,
            nothing_to_do=frozenset({"no_questions", "checked_today", "no_assistant_reachable"}),
        ),
        Kind(
            key="approval_digest",
            name="Approval digest",
            description="An email or a WhatsApp message to you each day that something waits "
            "for your approval, with a link. Nothing is sent on a day with nothing to decide.",
            permission="approvals.decide",
            # Someone's own notice: a colleague who may also approve is no one to stop it;
            # an owner or admin managing the team may.
            others="members.manage",
            department="governance",
            params=ApprovalDigestParams,
            title=_digest_title,
            run=_approval_digest,
            check=_digest_channel,
            nothing_to_do=frozenset({"nothing_waiting", "already_made", "no_number"}),
            # A person's own notice, turned on from the Approvals page. Offering it in chat
            # needs the assistant's eval set changed and run again (not done).
            by_chat=False,
            available=_can_send_notices,
            one_each=True,
        ),
        Kind(
            key="daily_grow",
            name="The Daily Grow by email",
            description="Your business on one page, every morning, in your inbox: yesterday's "
            "numbers, money and sales, what waits for you and what to do today. Best at 8 am.",
            permission="analytics.read",
            # Someone's own email: an owner or admin managing the team may stop it.
            others="members.manage",
            department="analytics",
            params=DailyGrowParams,
            title=lambda _p, _c: "The Daily Grow by email",
            run=_daily_grow,
            nothing_to_do=frozenset({"already_made"}),
            # Turned on from The Daily Grow's own page.
            by_chat=False,
            available=_can_email,
            one_each=True,
        ),
    )
}


def kind_of(key: str) -> Kind:
    found = CATALOGUE.get(key)
    if found is None:
        raise ProblemError(
            422, "unknown_kind", f"unknown kind {key!r}", {"kinds": sorted(CATALOGUE)}
        )
    return found


def parse_params(kind: Kind, params: dict[str, Any] | None) -> BaseModel:
    try:
        return kind.params.model_validate(params or {})
    except ValidationError as exc:
        errors = [
            {"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": e["type"]}
            for e in exc.errors()
        ]
        raise ProblemError(
            422, "invalid_params", f"invalid parameters for {kind.key}", errors
        ) from None


def refusal(problem: ProblemError) -> str:
    """A service's refusal as a plain sentence."""
    return _sentence(problem.title)[:500]
