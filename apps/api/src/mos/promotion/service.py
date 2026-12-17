"""Promotion suggestions (AUTONOMY_POLICY.md §6, backlog 8.4.3).

For each department and channel where a brand's agents asked for actions or wrote content
in the last 30 days, the four figures of §6 are computed in code over the records that
already exist, and compared with the thresholds. The result is a suggestion shown to
people who can read autonomy settings: nothing here writes anything, and no level ever
changes. A person raises it with the preview, acknowledgement and MFA step-up.

- ``override_rate`` (< 5%): of the agents' work there that a person dealt with in the
  window, the share a person overrode. Two kinds of record count:
  1. agents' action requests there whose approval a person decided in the window; overridden
     when rejected. An approval covers the exact payload (its hash), so a person cannot
     approve an edited request: editing means rejecting and asking again, which counts.
  2. master content (channel unset) and channel adaptations (their channel) that an agent
     wrote, created in the window, placed at the department of the agent's definition;
     counted once a person decided them (approved or rejected) or wrote a version based on
     them, and overridden when rejected or when a person's version is based on them
     (the person changed the agent's output). Open versions and versions only an agent
     revised are not counted yet.
- ``qa_first_pass_rate`` (>= 85%, registry KPI): of the channel's live content items (one
  brief and format) whose first QA review fell in the window, the share whose first review
  passed. QA reviews are kept per channel adaptation, so a place without a channel has none.
- ``policy_incidents`` (= 0): the agents' requests there that the gateway refused because a
  policy deny rule was the deciding step, the §7 incident as ``governance.service.submit``
  detects it for the automatic demotion (8.4.2).
- ``publishing_success_rate`` (>= 99%, registry KPI): of the executions of public-facing
  actions agents asked for there that finished in the window, the share that succeeded and
  were verified (published means verified).

Plus 30 days at the current level: since the newest setting that applies there (or the
organization's creation when none does). Missing is not zero: a rate with nothing to
divide by is ``unavailable`` with the reason, and an unavailable figure makes the place not
eligible (criterion status ``unavailable``), never a pass.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.agents.models import AgentExecution
from mos.agents.registry import registry as agents
from mos.creative.models import ChannelAdaptation, MasterContent, QaReview
from mos.governance import autonomy
from mos.governance.catalog import ACTION_TYPES, DEPARTMENTS
from mos.governance.models import ActionExecution, ActionRequest, Approval, AutonomySetting
from mos.measurement.engine import InputRow, calculate
from mos.measurement.registry import registry as kpis
from mos.measurement.values import MetricValue
from mos.tenancy.models import Organization

METHOD: Final = "promotion@1"
WINDOW_DAYS: Final = 30
TOP_LEVEL: Final = 5
# §6 thresholds, in percent.
MAX_OVERRIDE: Final = Decimal(5)
MIN_QA_FIRST_PASS: Final = Decimal(85)
MIN_PUBLISHING: Final = Decimal(99)
PUBLIC: Final = tuple(k for k, a in ACTION_TYPES.items() if a.public_facing)
FIGURES: Final = (
    "override_rate",
    "qa_first_pass_rate",
    "policy_incidents",
    "publishing_success_rate",
)

Status = Literal["met", "not_met", "unavailable"]
Place = tuple[str, str | None]


@dataclass(frozen=True)
class Criterion:
    key: str
    threshold: str
    status: Status

    @property
    def met(self) -> bool:
        return self.status == "met"


@dataclass(frozen=True)
class Suggestion:
    department: str
    channel: str | None
    level: int
    at_level_since: datetime
    days_at_level: int
    figures: dict[str, MetricValue]
    criteria: list[Criterion]
    eligible: bool
    suggested_level: int | None
    reasons: list[str]


def _period(start: datetime, end: datetime) -> tuple[date, date]:
    return start.date(), (end - timedelta(microseconds=1)).date()


def _unavailable(key: str, unit: str, reason: str, period: tuple[date, date]) -> MetricValue:
    return MetricValue(
        kpi=key,
        version=1,
        status="unavailable",
        value=None,
        unit=unit,
        classification="unavailable",
        reason=reason,
        period=period,
    )


def rate(key: str, part: int, whole: int, period: tuple[date, date], missing: str) -> MetricValue:
    """``part`` of ``whole`` in percent to two places; unavailable when ``whole`` is 0.
    A registry KPI (``qa_first_pass_rate``, ``publishing_success_rate``) is calculated by
    the measurement engine from its registry formula; ``override_rate`` has no registry
    entry and is calculated here the same way."""
    kpi = kpis().get(key)
    a, b = list(kpi.inputs) if kpi is not None else ["part", "whole"]
    if whole == 0:
        found = _unavailable(key, "percent", missing, period)
        return found.model_copy(
            update={
                "version": kpi.version if kpi is not None else 1,
                "inputs": {a: str(part), b: "0"},
            }
        )
    if kpi is not None:
        # Numerator then denominator, in the registry's order.
        value = calculate(kpi, [InputRow({a: part, b: whole})])
        return value.model_copy(update={"period": period, "rows": whole})
    share = (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.01"))
    return MetricValue(
        kpi=key,
        version=1,
        status="ok",
        value=str(share),
        unit="percent",
        classification="calculated",
        inputs={a: str(part), b: str(whole)},
        rows=whole,
        period=period,
    )


def count(key: str, n: int, period: tuple[date, date]) -> MetricValue:
    return MetricValue(
        kpi=key,
        version=1,
        status="ok",
        value=str(n),
        unit="count",
        classification="measured",
        rows=n,
        period=period,
    )


def judge(
    level: int, days_at_level: int, figures: dict[str, MetricValue]
) -> tuple[list[Criterion], bool, list[str]]:
    """Each §6 criterion against its figure, whether all hold, and why not in words. A
    missing or unavailable figure is ``unavailable``, never met."""

    def check(key: str, threshold: str, ok: bool | None) -> Criterion:
        return Criterion(
            key, threshold, "unavailable" if ok is None else "met" if ok else "not_met"
        )

    def value(key: str) -> Decimal | None:
        f = figures.get(key)
        return Decimal(f.value) if f is not None and f.status == "ok" and f.value else None

    def test(key: str, ok: bool) -> bool | None:
        return None if value(key) is None else ok

    override, qa, incidents, published = (value(k) for k in FIGURES)
    criteria = [
        check("days_at_level", ">= 30", days_at_level >= WINDOW_DAYS),
        check("override_rate", "< 5%", test("override_rate", (override or 0) < MAX_OVERRIDE)),
        check(
            "qa_first_pass_rate",
            ">= 85%",
            test("qa_first_pass_rate", (qa or 0) >= MIN_QA_FIRST_PASS),
        ),
        check("policy_incidents", "= 0", test("policy_incidents", incidents == 0)),
        check(
            "publishing_success_rate",
            ">= 99%",
            test("publishing_success_rate", (published or 0) >= MIN_PUBLISHING),
        ),
    ]
    reasons = []
    if level >= TOP_LEVEL:
        reasons.append("already at the highest level")
    for c in criteria:
        if c.status == "met":
            continue
        f = figures.get(c.key)
        if c.status == "unavailable":
            why = f.reason if f is not None and f.reason else "no figure"
            reasons.append(f"{c.key}: unavailable ({why})")
        elif c.key == "days_at_level":
            reasons.append(f"days_at_level: {days_at_level} of {WINDOW_DAYS}")
        else:
            reasons.append(f"{c.key}: {f.value if f else None}, needs {c.threshold}")
    return criteria, level < TOP_LEVEL and all(c.met for c in criteria), reasons


def _place[*Ts](query: Select[*Ts], department: str, channel: str | None) -> Select[*Ts]:
    return query.where(
        ActionRequest.department == department,
        ActionRequest.channel.is_not_distinct_from(channel),
    )


def _department(agent_id: str, version: int) -> str | None:
    found = agents().get(agent_id, version) or agents().get(agent_id)
    return found.department if found is not None else None


async def _agent_outputs(
    session: AsyncSession, brand_id: UUID, start: datetime, end: datetime
) -> dict[Place, tuple[int, int]]:
    """Agent-written master content and adaptations created in the window, by place:
    (overridden, counted) as the module docstring defines them."""
    out: dict[Place, tuple[int, int]] = {}
    models: tuple[type[MasterContent] | type[ChannelAdaptation], ...] = (
        MasterContent,
        ChannelAdaptation,
    )
    for model in models:
        later = aliased(model)
        by_person = (
            select(later.id)
            .where(later.based_on_id == model.id, later.author_type == "user")
            .exists()
        )
        channel = model.channel if model is ChannelAdaptation else None
        rows = (
            await session.execute(
                select(
                    AgentExecution.agent_id,
                    AgentExecution.agent_version,
                    *([channel] if channel is not None else []),
                    func.count().filter(or_(model.decided_at.is_not(None), by_person)),
                    func.count().filter(or_(model.status == "rejected", by_person)),
                )
                .join(AgentExecution, AgentExecution.id == model.agent_execution_id)
                .where(
                    model.brand_id == brand_id,
                    model.author_type == "agent",
                    model.data_realm == "live",
                    model.created_at >= start,
                    model.created_at < end,
                )
                .group_by(
                    AgentExecution.agent_id,
                    AgentExecution.agent_version,
                    *([channel] if channel is not None else []),
                )
            )
        ).all()
        for row in rows:
            department = _department(str(row[0]), int(row[1]))
            if department is None:
                continue
            place = (department, str(row[2]) if channel is not None else None)
            counted, overridden = int(row[-2]), int(row[-1])
            if counted == 0:
                continue
            before = out.get(place, (0, 0))
            out[place] = (before[0] + overridden, before[1] + counted)
    return out


async def _figures(
    session: AsyncSession,
    brand_id: UUID,
    department: str,
    channel: str | None,
    start: datetime,
    end: datetime,
    outputs: tuple[int, int],
) -> dict[str, MetricValue]:
    period = _period(start, end)
    agent = and_(ActionRequest.brand_id == brand_id, ActionRequest.requester_type == "agent")

    decided = _place(
        select(Approval.status, func.count())
        .join(ActionRequest, ActionRequest.id == Approval.action_request_id)
        .where(
            agent,
            Approval.status.in_(("approved", "rejected")),
            Approval.decided_at >= start,
            Approval.decided_at < end,
        )
        .group_by(Approval.status),
        department,
        channel,
    )
    by_status: dict[str, int] = {str(s): int(n) for s, n in (await session.execute(decided)).all()}
    rejected = by_status.get("rejected", 0)
    override = rate(
        "override_rate",
        rejected + outputs[0],
        rejected + by_status.get("approved", 0) + outputs[1],
        period,
        "no agent request or agent-written content here was decided or changed by a person"
        " in the last 30 days",
    )

    # The 8.4.2 incident: refused, and the deciding (last) reason is a policy rule.
    incidents = await session.scalar(
        _place(
            select(func.count())
            .select_from(ActionRequest)
            .where(
                agent,
                ActionRequest.decision == "deny",
                ActionRequest.reasons[-1]["step"].astext == "policy",
                ActionRequest.created_at >= start,
                ActionRequest.created_at < end,
            ),
            department,
            channel,
        )
    )

    finished = _place(
        select(
            func.count(),
            func.count().filter(
                ActionExecution.status == "succeeded", ActionExecution.verified.is_(True)
            ),
        )
        .select_from(ActionExecution)
        .join(ActionRequest, ActionRequest.id == ActionExecution.action_request_id)
        .where(
            agent,
            ActionRequest.action_type.in_(PUBLIC),
            ActionExecution.status != "executing",
            ActionExecution.finished_at >= start,
            ActionExecution.finished_at < end,
        ),
        department,
        channel,
    )
    row = (await session.execute(finished)).one()
    publishing = rate(
        "publishing_success_rate",
        int(row[1]),
        int(row[0]),
        period,
        "no public-facing action an agent asked for here finished in the last 30 days",
    )

    if channel is None:
        qa = rate("qa_first_pass_rate", 0, 0, period, "QA first pass is measured per channel")
    else:
        # The first review of each content item (brief and format) on the channel.
        first = (
            select(
                QaReview.outcome,
                QaReview.created_at,
                func.row_number()
                .over(
                    partition_by=(ChannelAdaptation.brief_id, ChannelAdaptation.format),
                    order_by=(QaReview.created_at, QaReview.id),
                )
                .label("n"),
            )
            .join(ChannelAdaptation, ChannelAdaptation.id == QaReview.channel_adaptation_id)
            .where(
                QaReview.brand_id == brand_id,
                ChannelAdaptation.channel == channel,
                ChannelAdaptation.data_realm == "live",
            )
            .subquery()
        )
        qa_row = (
            await session.execute(
                select(func.count(), func.count().filter(first.c.outcome == "passed")).where(
                    first.c.n == 1, first.c.created_at >= start, first.c.created_at < end
                )
            )
        ).one()
        qa = rate(
            "qa_first_pass_rate",
            int(qa_row[1]),
            int(qa_row[0]),
            period,
            "nothing on this channel had its first QA review in the last 30 days",
        )
    return {
        "override_rate": override,
        "qa_first_pass_rate": qa,
        "policy_incidents": count("policy_incidents", int(incidents or 0), period),
        "publishing_success_rate": publishing,
    }


def _level(
    settings: Sequence[AutonomySetting], brand_id: UUID, department: str, channel: str | None
) -> int:
    """The department's level there: the lowest over the action types it may request."""
    keys = [
        k for k, a in ACTION_TYPES.items() if department in a.departments and not a.always_human
    ]
    return min(
        (autonomy.resolve(settings, brand_id, department, channel, k) for k in keys),
        default=autonomy.DEFAULT_LEVEL,
    )


def _since(
    settings: Sequence[AutonomySetting],
    brand_id: UUID,
    department: str,
    channel: str | None,
    created: datetime,
) -> datetime:
    applying = [
        s.created_at
        for s in settings
        if s.brand_id in (None, brand_id)
        and s.department in (None, department)
        and s.channel in (None, channel)
    ]
    return max([created, *applying])


async def suggestions(
    session: AsyncSession, org_id: UUID, brand_id: UUID, now: datetime | None = None
) -> list[Suggestion]:
    """One per department and channel where the brand's agents asked for something or
    wrote content in the last 30 days, in a stable order. Reads only."""
    end = now or datetime.now(UTC)
    start = end - timedelta(days=WINDOW_DAYS)
    requested = (
        await session.execute(
            select(ActionRequest.department, ActionRequest.channel)
            .where(
                ActionRequest.brand_id == brand_id,
                ActionRequest.requester_type == "agent",
                ActionRequest.created_at >= start,
                ActionRequest.created_at < end,
                ActionRequest.department.in_(DEPARTMENTS),
            )
            .distinct()
        )
    ).all()
    outputs = await _agent_outputs(session, brand_id, start, end)
    pairs: set[Place] = {(str(d), c) for d, c in requested} | set(outputs)
    org = await session.get(Organization, org_id)
    created = org.created_at if org is not None else start
    settings = list(
        await session.scalars(
            select(AutonomySetting).where(
                AutonomySetting.superseded_at.is_(None),
                or_(AutonomySetting.brand_id.is_(None), AutonomySetting.brand_id == brand_id),
            )
        )
    )
    out = []
    for department, channel in sorted(pairs, key=lambda p: (p[0], p[1] or "")):
        level = _level(settings, brand_id, department, channel)
        since = _since(settings, brand_id, department, channel, created)
        days = max(0, (end - since).days)
        figures = await _figures(
            session,
            brand_id,
            department,
            channel,
            start,
            end,
            outputs.get((department, channel), (0, 0)),
        )
        criteria, eligible, reasons = judge(level, days, figures)
        out.append(
            Suggestion(
                department,
                channel,
                level,
                since,
                days,
                figures,
                criteria,
                eligible,
                level + 1 if eligible else None,
                reasons,
            )
        )
    return out
