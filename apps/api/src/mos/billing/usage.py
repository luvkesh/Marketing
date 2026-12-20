"""``usage_meter@1`` (backlog 9.2.1): an organization's usage in one calendar month (UTC),
computed only from the ledgers other modules already keep, never from counters kept on the
side, so the same month always gives the same figures (P9 exit 3).

What each figure counts, and from which ledger:

- ``usage.ai_cost`` and ``usage.media_cost``: ``model_usage`` rows made in the month (every
  provider attempt, failed ones included, priced with their stored price version), media
  being task type ``media.image``. Summed per currency, never across currencies; the exact
  nanos are kept and the figure is in minor units, rounded half up.
- ``usage.posts_published``: publications sent through a platform's API and verified by its
  read (constraint 9), by when they were published. Assisted posts are left out: a person
  gives their link and time, so they are not a verified publish and their time can be
  backdated.
- ``usage.emails_sent`` and ``usage.whatsapp_messages_sent``: campaign and broadcast
  messages handed to the provider in the month (``sent_at``, set once; ``unknown`` answers
  count because they may have gone).
- ``usage.observations_synced``: ``metric_observation`` rows recorded in the month.
- ``usage.active_seats``: memberships active at any time in the month, replayed from the
  ``membership.created`` and ``membership.updated`` audit events (the membership row itself
  changes in place, the audit log does not).
- ``usage.gateway_decisions``: ``action_request`` rows (one Action Gateway decision each).

Realms: posts, emails, WhatsApp messages and observations carry a data realm and are given
per realm (``live``, ``demo``, ``test``), each separately; only ``live`` is billable. Model
calls, gateway decisions and seats have no realm and are counted whole.

Each ledger's rows are also digested (sha256 over their ordered ids), and the inputs hash is
the sha256 of the canonical JSON of the meter, organization, month, ledgers and figures.
Closing a month (an owner) stores all of it in ``usage_statement``; recomputing it later and
comparing the hash shows whether any ledger row of the month has changed since.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import Select, String, cast, func, literal_column, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.audit.models import AuditEvent
from mos.billing.models import UsageStatement
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.email.models import CampaignMessage, EmailCampaign
from mos.governance.models import ActionRequest
from mos.measurement.models import MetricObservation
from mos.measurement.values import MetricValue
from mos.model_gateway.media import TASK_TYPE as MEDIA_TASK_TYPE
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.quota import NANOS_PER_MINOR
from mos.publishing.models import Publication
from mos.whatsapp.models import BroadcastMessage, WhatsAppBroadcast

METER: Final = "usage_meter"
VERSION: Final = 1
METER_REF: Final = f"{METER}@{VERSION}"
REALMS: Final = ("live", "demo", "test")
# Rows stamped by a transaction still open at midnight land in the month that just ended:
# a month can be closed only this long after it ended.
SETTLE: Final = timedelta(hours=1)


@dataclass(frozen=True)
class Month:
    first: date

    @classmethod
    def parse(cls, text: str) -> "Month":
        try:
            parsed = datetime.strptime(text, "%Y-%m").date()
        except ValueError as e:
            raise ProblemError(422, "validation_failed", "give the month as YYYY-MM") from e
        return cls(parsed)

    @classmethod
    def of(cls, now: datetime) -> "Month":
        return cls(now.astimezone(UTC).date().replace(day=1))

    @property
    def label(self) -> str:
        return self.first.strftime("%Y-%m")

    @property
    def start(self) -> datetime:
        return datetime(self.first.year, self.first.month, 1, tzinfo=UTC)

    @property
    def end(self) -> datetime:
        year, month = divmod(self.first.month, 12)
        return datetime(self.first.year + year, month + 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Ledger:
    rows: int
    ids_sha256: str

    def as_dict(self) -> dict[str, Any]:
        return {"rows": self.rows, "ids_sha256": self.ids_sha256}


@dataclass(frozen=True)
class Usage:
    organization_id: UUID
    month: Month
    figures: list[MetricValue]
    ledgers: dict[str, Ledger]
    inputs_sha256: str

    def figures_json(self) -> list[dict[str, Any]]:
        return [f.model_dump(mode="json") for f in self.figures]

    def ledgers_json(self) -> dict[str, Any]:
        return {name: ledger.as_dict() for name, ledger in sorted(self.ledgers.items())}


@dataclass(frozen=True)
class MonthUsage:
    usage: Usage
    # The month has not ended long enough ago to be closed.
    open: bool
    statement: UsageStatement | None

    @property
    def matches_statement(self) -> bool | None:
        if self.statement is None:
            return None
        return self.statement.inputs_sha256 == self.usage.inputs_sha256


def _digest_of(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


async def _ledger(session: AsyncSession, ids: Select[Any]) -> Ledger:
    """Row count and the sha256 (hex) of the rows' ids in order, both computed in Postgres.
    ``ids`` selects one column named ``id``."""
    sub = ids.subquery()
    text_id = cast(sub.c.id, String)
    joined = func.string_agg(text_id, aggregate_order_by(literal_column("','"), text_id))
    digest = func.encode(func.sha256(func.convert_to(func.coalesce(joined, ""), "UTF8")), "hex")
    rows, sha = (await session.execute(select(func.count(), digest).select_from(sub))).one()
    return Ledger(int(rows), str(sha))


def _period(month: Month) -> tuple[date, date]:
    return month.first, (month.end - timedelta(days=1)).date()


def _count(
    month: Month, name: str, ledger: str, n: int, *, realm: str | None = None, **inputs: str
) -> MetricValue:
    return MetricValue(
        kpi=f"usage.{name}",
        version=VERSION,
        status="ok",
        value=str(n),
        unit="count",
        classification="measured",
        inputs=dict(inputs),
        rows=n,
        context={"meter": METER_REF, "ledger": ledger},
        period=_period(month),
        data_realm=realm,
    )


def cost_value(month: Month, name: str, currency: str, nanos: int, rows: int) -> MetricValue:
    """``usage.<name>``: model_usage spend in minor units (unavailable for an unknown
    currency), as the meter gives it; the platform back office uses it too."""
    common: dict[str, Any] = {
        "kpi": f"usage.{name}",
        "version": VERSION,
        "unit": "minor",
        "currency": currency,
        "inputs": {"cost_nanos": str(nanos)},
        "rows": rows,
        "context": {"meter": METER_REF, "ledger": "model_usage"},
        "period": _period(month),
    }
    per_minor = NANOS_PER_MINOR.get(currency)
    if per_minor is None:
        return MetricValue(
            **common,
            status="unavailable",
            value=None,
            classification="unavailable",
            reason=f"no minor unit size is known for {currency}",
        )
    return MetricValue(
        **common,
        status="ok",
        value=str((nanos + per_minor // 2) // per_minor),
        classification="calculated",
        notes=["Each call priced by its stored price version; rounded half up to minor units."],
    )


async def _model_costs(
    session: AsyncSession, org_id: UUID, month: Month
) -> tuple[list[MetricValue], Ledger]:
    where = (
        ModelUsage.organization_id == org_id,
        ModelUsage.created_at >= month.start,
        ModelUsage.created_at < month.end,
    )
    media = ModelUsage.task_type == MEDIA_TASK_TYPE
    found = (
        await session.execute(
            select(media, ModelUsage.currency, func.sum(ModelUsage.cost_nanos), func.count())
            .where(*where)
            .group_by(media, ModelUsage.currency)
        )
    ).all()
    sums = {(bool(m), str(c)): (int(n or 0), int(rows)) for m, c, n, rows in found}
    currencies = sorted(set(NANOS_PER_MINOR) | {c for _, c in sums})
    figures = [
        cost_value(month, name, currency, *sums.get((is_media, currency), (0, 0)))
        for name, is_media in (("ai_cost", False), ("media_cost", True))
        for currency in currencies
    ]
    return figures, await _ledger(session, select(ModelUsage.id).where(*where))


async def _by_realm(
    session: AsyncSession, month: Month, name: str, ledger: str, ids: Select[UUID, str]
) -> tuple[list[MetricValue], Ledger]:
    """``ids`` selects the ledger rows' ``id`` and ``realm``."""
    sub = ids.subquery()
    found = await session.execute(select(sub.c.realm, func.count()).group_by(sub.c.realm))
    counts = {str(realm): int(n) for realm, n in found}
    figures = [_count(month, name, ledger, counts.get(r, 0), realm=r) for r in REALMS]
    return figures, await _ledger(session, select(sub.c.id))


async def _seats(session: AsyncSession, org_id: UUID, month: Month) -> tuple[MetricValue, Ledger]:
    where = (
        AuditEvent.organization_id == org_id,
        AuditEvent.entity_type == "membership",
        AuditEvent.action.in_(("membership.created", "membership.updated")),
        AuditEvent.occurred_at < month.end,
    )
    events = await session.execute(
        select(AuditEvent.entity_id, AuditEvent.action, AuditEvent.data, AuditEvent.occurred_at)
        .where(*where)
        .order_by(AuditEvent.seq)
    )
    # Each membership's state when the month began, and those made active during it.
    before: dict[UUID | None, bool] = {}
    seats: set[UUID | None] = set()
    for membership, action, data, occurred in events:
        # A change says what the membership was just before it, too.
        was_active = False
        if action == "membership.created":
            active = True
        else:
            change = data or {}
            active = (change.get("after") or {}).get("status", "active") == "active"
            was_active = (change.get("before") or {}).get("status") == "active"
        if occurred < month.start:
            before[membership] = active
        elif active or was_active:
            seats.add(membership)
    seats |= {m for m, active in before.items() if active}
    figure = _count(month, "active_seats", "audit_event", len(seats))
    figure.notes.append("Memberships active at any time in the month, from the audit log.")
    return figure, await _ledger(session, select(AuditEvent.id).where(*where))


async def _decisions(
    session: AsyncSession, org_id: UUID, month: Month
) -> tuple[MetricValue, Ledger]:
    where = (
        ActionRequest.organization_id == org_id,
        ActionRequest.created_at >= month.start,
        ActionRequest.created_at < month.end,
    )
    found = await session.execute(
        select(ActionRequest.decision, func.count()).where(*where).group_by(ActionRequest.decision)
    )
    by_decision = {str(d): int(n) for d, n in found}
    figure = _count(
        month,
        "gateway_decisions",
        "action_request",
        sum(by_decision.values()),
        **{d: str(n) for d, n in sorted(by_decision.items())},
    )
    return figure, await _ledger(session, select(ActionRequest.id).where(*where))


async def compute(session: AsyncSession, ctx: OrgContext, month: Month) -> Usage:
    """``usage_meter@1`` for the month, from the ledgers alone."""
    org = ctx.org_id
    in_month = (month.start, month.end)
    figures: list[MetricValue] = []
    ledgers: dict[str, Ledger] = {}

    costs, ledgers["model_usage"] = await _model_costs(session, org, month)
    figures += costs
    posts, ledgers["publication"] = await _by_realm(
        session,
        month,
        "posts_published",
        "publication",
        select(Publication.id, Publication.data_realm.label("realm")).where(
            Publication.organization_id == org,
            Publication.mode == "api",
            Publication.external_id.is_not(None),
            Publication.verified_at.is_not(None),
            Publication.published_at >= in_month[0],
            Publication.published_at < in_month[1],
        ),
    )
    figures += posts
    emails, ledgers["email_message"] = await _by_realm(
        session,
        month,
        "emails_sent",
        "email_message",
        select(CampaignMessage.id, EmailCampaign.data_realm.label("realm"))
        .join(
            EmailCampaign,
            (EmailCampaign.id == CampaignMessage.campaign_id)
            & (EmailCampaign.organization_id == CampaignMessage.organization_id),
        )
        .where(
            CampaignMessage.organization_id == org,
            CampaignMessage.sent_at >= in_month[0],
            CampaignMessage.sent_at < in_month[1],
        ),
    )
    figures += emails
    whatsapp, ledgers["whatsapp_broadcast_message"] = await _by_realm(
        session,
        month,
        "whatsapp_messages_sent",
        "whatsapp_broadcast_message",
        select(BroadcastMessage.id, WhatsAppBroadcast.data_realm.label("realm"))
        .join(
            WhatsAppBroadcast,
            (WhatsAppBroadcast.id == BroadcastMessage.broadcast_id)
            & (WhatsAppBroadcast.organization_id == BroadcastMessage.organization_id),
        )
        .where(
            BroadcastMessage.organization_id == org,
            BroadcastMessage.sent_at >= in_month[0],
            BroadcastMessage.sent_at < in_month[1],
        ),
    )
    figures += whatsapp
    observations, ledgers["metric_observation"] = await _by_realm(
        session,
        month,
        "observations_synced",
        "metric_observation",
        select(MetricObservation.id, MetricObservation.data_realm.label("realm")).where(
            MetricObservation.organization_id == org,
            MetricObservation.observed_at >= in_month[0],
            MetricObservation.observed_at < in_month[1],
        ),
    )
    figures += observations
    seats, ledgers["audit_event"] = await _seats(session, org, month)
    decisions, ledgers["action_request"] = await _decisions(session, org, month)
    figures += [seats, decisions]

    usage = Usage(org, month, figures, ledgers, "")
    digest = _digest_of(
        {
            "meter": METER_REF,
            "organization_id": str(org),
            "month": month.label,
            "ledgers": usage.ledgers_json(),
            "figures": usage.figures_json(),
        }
    )
    return Usage(org, month, figures, ledgers, digest)


def _all_brands(ctx: OrgContext) -> None:
    if ctx.brand_ids is not None:
        raise ProblemError(
            403, "all_brands_needed", "usage covers the whole organization: ask an owner"
        )


async def statement(session: AsyncSession, ctx: OrgContext, month: Month) -> UsageStatement | None:
    found: UsageStatement | None = await session.scalar(
        select(UsageStatement).where(
            UsageStatement.organization_id == ctx.org_id, UsageStatement.month == month.first
        )
    )
    return found


async def statements(session: AsyncSession, ctx: OrgContext) -> list[UsageStatement]:
    _all_brands(ctx)
    rows = await session.scalars(
        select(UsageStatement)
        .where(UsageStatement.organization_id == ctx.org_id)
        .order_by(UsageStatement.month.desc())
    )
    return list(rows)


def closable(month: Month, now: datetime) -> bool:
    return now >= month.end + SETTLE


async def month_usage(
    session: AsyncSession, ctx: OrgContext, month: Month, now: datetime
) -> MonthUsage:
    _all_brands(ctx)
    if month.first > Month.of(now).first:
        raise ProblemError(422, "month_in_future", "that month has not started yet")
    return MonthUsage(
        await compute(session, ctx, month),
        not closable(month, now),
        await statement(session, ctx, month),
    )


async def close_month(
    session: AsyncSession, ctx: OrgContext, month: Month, now: datetime
) -> UsageStatement:
    """Freeze a month that has ended (and settled) as its statement, once. Audited."""
    _all_brands(ctx)
    if ctx.user_id is None:
        raise ProblemError(403, "person_needed", "a person closes a month")
    if not closable(month, now):
        raise ProblemError(
            409,
            "month_open",
            f"{month.label} can be closed from {month.end + SETTLE:%Y-%m-%d %H:%M} UTC",
        )
    if await statement(session, ctx, month) is not None:
        raise ProblemError(409, "already_closed", f"{month.label} is already closed")
    usage = await compute(session, ctx, month)
    row = UsageStatement(
        organization_id=ctx.org_id,
        month=month.first,
        meter=METER_REF,
        figures=usage.figures_json(),
        ledgers=usage.ledgers_json(),
        inputs_sha256=usage.inputs_sha256,
        closed_by=ctx.user_id,
    )
    session.add(row)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as e:
        raise ProblemError(409, "already_closed", f"{month.label} is already closed") from e
    await session.refresh(row)
    await audit.record(
        session,
        ctx,
        "usage.statement.closed",
        "usage_statement",
        row.id,
        {
            "month": month.label,
            "meter": METER_REF,
            "inputs_sha256": usage.inputs_sha256,
            "rows": {name: ledger.rows for name, ledger in sorted(usage.ledgers.items())},
        },
    )
    return row
