"""Promotion suggestions (AUTONOMY_POLICY.md §6, backlog 8.4.3).

For each department and channel where a brand's agents asked for actions in the last 30
days, the four figures of §6 are computed in code over the records that already exist,
and compared with the thresholds. The result is a suggestion shown to owners: nothing here
changes a level. A person raises it with the preview, acknowledgement and MFA step-up.

- ``override_rate``: of the agents' requests there that a person decided in the window,
  the share rejected (< 5%).
- ``qa_first_pass``: of the channel's adaptations first reviewed in the window, the share
  whose first QA review passed (>= 85%). QA reviews are kept per channel, so a pair with
  no channel has none.
- ``policy_incidents``: the agents' requests there that a policy deny rule refused in the
  window (the policy incident of §7; must be 0).
- ``publishing_success``: of the executions of public-facing actions there that finished
  in the window, the share that succeeded and were verified (>= 99%).

Plus 30 days at the current level: since the newest setting that applies there (or the
organization's creation when none does). Missing is not zero: a rate with nothing to
divide by is ``unavailable`` with the reason, and an unavailable figure is never eligible.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Final
from uuid import UUID

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.creative.models import ChannelAdaptation, QaReview
from mos.governance import autonomy
from mos.governance.catalog import ACTION_TYPES, DEPARTMENTS
from mos.governance.models import ActionExecution, ActionRequest, Approval, AutonomySetting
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


@dataclass(frozen=True)
class Criterion:
    key: str
    threshold: str
    met: bool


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


def rate(key: str, part: int, whole: int, period: tuple[date, date], missing: str) -> MetricValue:
    """``part`` of ``whole`` in percent to two places; unavailable when ``whole`` is 0."""
    inputs = {"part": str(part), "whole": str(whole)}
    if whole == 0:
        return MetricValue(
            kpi=key,
            version=1,
            status="unavailable",
            value=None,
            unit="percent",
            classification="unavailable",
            reason=missing,
            inputs=inputs,
            period=period,
        )
    value = (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.01"))
    return MetricValue(
        kpi=key,
        version=1,
        status="ok",
        value=str(value),
        unit="percent",
        classification="calculated",
        inputs=inputs,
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
    """Each §6 criterion against its figure, whether all hold, and why not in words."""

    def value(key: str) -> Decimal | None:
        f = figures[key]
        return Decimal(f.value) if f.status == "ok" and f.value is not None else None

    override, qa, incidents, published = (
        value("override_rate"),
        value("qa_first_pass"),
        value("policy_incidents"),
        value("publishing_success"),
    )
    criteria = [
        Criterion("days_at_level", ">= 30", days_at_level >= WINDOW_DAYS),
        Criterion("override_rate", "< 5%", override is not None and override < MAX_OVERRIDE),
        Criterion("qa_first_pass", ">= 85%", qa is not None and qa >= MIN_QA_FIRST_PASS),
        Criterion("policy_incidents", "= 0", incidents is not None and incidents == 0),
        Criterion(
            "publishing_success",
            ">= 99%",
            published is not None and published >= MIN_PUBLISHING,
        ),
    ]
    reasons = []
    if level >= TOP_LEVEL:
        reasons.append("already at the highest level")
    for c in criteria:
        if c.met:
            continue
        f = figures.get(c.key)
        if f is not None and f.status != "ok":
            reasons.append(f"{c.key}: {f.reason}")
        elif c.key == "days_at_level":
            reasons.append(f"days_at_level: {days_at_level} of {WINDOW_DAYS}")
        else:
            shown = f.value if f is not None else None
            reasons.append(f"{c.key}: {shown}, needs {c.threshold}")
    return criteria, level < TOP_LEVEL and all(c.met for c in criteria), reasons


def _place[*Ts](query: Select[*Ts], department: str, channel: str | None) -> Select[*Ts]:
    return query.where(
        ActionRequest.department == department,
        ActionRequest.channel.is_not_distinct_from(channel),
    )


async def _figures(
    session: AsyncSession,
    brand_id: UUID,
    department: str,
    channel: str | None,
    start: datetime,
    end: datetime,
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
    by_status: dict[str, int] = {
        str(s): int(n) for s, n in (await session.execute(decided)).all()
    }
    rejected = by_status.get("rejected", 0)
    override = rate(
        "override_rate",
        rejected,
        rejected + by_status.get("approved", 0),
        period,
        "no agent action here was decided by a person in the last 30 days",
    )

    incidents = await session.scalar(
        _place(
            select(func.count())
            .select_from(ActionRequest)
            .where(
                agent,
                ActionRequest.decision == "deny",
                ActionRequest.reasons.contains([{"step": "policy"}]),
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
        "publishing_success",
        int(row[1]),
        int(row[0]),
        period,
        "no public-facing action an agent asked for here finished in the last 30 days",
    )

    if channel is None:
        qa = rate("qa_first_pass", 0, 0, period, "QA first pass is measured per channel")
    else:
        first = (
            select(
                QaReview.channel_adaptation_id,
                QaReview.outcome,
                QaReview.created_at,
                func.row_number()
                .over(
                    partition_by=QaReview.channel_adaptation_id,
                    order_by=(QaReview.created_at, QaReview.id),
                )
                .label("n"),
            )
            .join(ChannelAdaptation, ChannelAdaptation.id == QaReview.channel_adaptation_id)
            .where(QaReview.brand_id == brand_id, ChannelAdaptation.channel == channel)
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
            "qa_first_pass",
            int(qa_row[1]),
            int(qa_row[0]),
            period,
            "nothing on this channel had its first QA review in the last 30 days",
        )
    return {
        "override_rate": override,
        "qa_first_pass": qa,
        "policy_incidents": count("policy_incidents", int(incidents or 0), period),
        "publishing_success": publishing,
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
    """One per department and channel where the brand's agents asked for something in the
    last 30 days, in a stable order."""
    end = now or datetime.now(UTC)
    start = end - timedelta(days=WINDOW_DAYS)
    pairs = (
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
        figures = await _figures(session, brand_id, department, channel, start, end)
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
