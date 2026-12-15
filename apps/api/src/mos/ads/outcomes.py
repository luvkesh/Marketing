"""What each paid campaign decision led to (backlog 7.4.3, P7 exit criterion 3).

An executed decision expects something of a KPI within some days: up or down by a
percentage, or at most or at least a value. Once those days are over and the platform's
numbers for them are settled, the observed outcome is filled in from measurement
(``mos.measurement.ads``, the registry's formula over the campaign's own days) and the
decision is ``evaluated``:

- the days judged: from the day it took effect (``evaluate_after`` less ``within_days``)
  for ``within_days`` days;
- for an increase or a decrease, the same number of days just before, cut at the
  campaign's first day (a KPI that sums its inputs needs the whole run; a launch has no
  days before it, so its change is unavailable);
- the change in percent and whether it met what was expected, in code with decimals.

Missing is not zero: a value the platform did not report, or a zero denominator, makes the
outcome ``unavailable`` with the reason, and ``met`` is then unknown (null). Values the
platform may still revise wait; a decision whose numbers never came is evaluated as
unavailable once the source's settlement days after its window have passed.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import AdCampaign, AdDecision
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.integrations.models import IntegrationAccount
from mos.measurement import ads as ad_numbers
from mos.measurement.models import DataSource
from mos.measurement.values import MetricValue
from mos.outbox import service as outbox

EVALUATED: Final = "ads.decision.evaluated"
RELATIVE: Final = ("increase", "decrease")
# Most decisions looked at in one run; the next sync takes the rest.
PER_RUN: Final = 200


@dataclass(frozen=True)
class Evaluated:
    evaluated: int
    waiting: int


def _shown(v: ad_numbers.CampaignValue) -> dict[str, Any]:
    m: MetricValue = v.value
    return {
        "status": m.status,
        "value": m.value,
        "unit": m.unit,
        "classification": m.classification,
        "reason": m.reason,
        "notes": list(m.notes),
        "first_day": m.period[0].isoformat() if m.period else None,
        "last_day": m.period[1].isoformat() if m.period else None,
        "days_reported": v.days_reported,
        "days": v.days,
        "observation_ids": [str(i) for i in v.observation_ids],
    }


def _decimal(text: str | None) -> Decimal | None:
    try:
        return Decimal(text) if text is not None else None
    except InvalidOperation:
        return None


def judge(
    expected: dict[str, Any], after: MetricValue, before: MetricValue | None
) -> dict[str, Any]:
    """The change and whether it met what was expected; unavailable when a value is."""
    direction = str(expected.get("direction"))
    now_value = _decimal(after.value) if after.status == "ok" else None
    if now_value is None:
        return {"met": None, "change_percent": None, "reason": after.reason or "no value"}
    if direction in RELATIVE:
        then = _decimal(before.value) if before is not None and before.status == "ok" else None
        if then is None:
            why = (before.reason if before is not None else None) or "no days before it"
            return {"met": None, "change_percent": None, "reason": f"Before: {why}"}
        if then == 0:
            return {
                "met": None,
                "change_percent": None,
                "reason": "Before: the value was 0, so a change in percent has no base.",
            }
        change = (now_value - then) / abs(then) * 100
        wanted = Decimal(int(expected.get("change_percent", 0)))
        met = change >= wanted if direction == "increase" else change <= -wanted
        return {"met": met, "change_percent": str(change.quantize(Decimal("0.01"))), "reason": None}
    target = _decimal(str(expected.get("target")))
    if target is None:
        return {"met": None, "change_percent": None, "reason": "the target is not a number"}
    met = now_value <= target if direction == "at_most" else now_value >= target
    return {"met": met, "change_percent": None, "reason": None}


async def _observe(
    session: AsyncSession,
    c: AdCampaign,
    d: AdDecision,
    source: DataSource,
    today: date,
) -> dict[str, Any] | None:
    """The observed outcome, or None while the numbers may still change."""
    assert d.evaluate_after is not None  # noqa: S101 (executed)
    assert c.platform_ref is not None  # noqa: S101 (launched)
    within = int(d.expected_outcome.get("within_days", 1))
    start = d.evaluate_after - timedelta(days=within)
    last = d.evaluate_after - timedelta(days=1)
    kpi_key = str(d.expected_outcome.get("kpi_key"))
    common: dict[str, Any] = {
        "data_source_id": source.id,
        "campaign_ref": c.platform_ref,
        "kpi_key": kpi_key,
        "today": today,
    }
    after = await ad_numbers.campaign_kpi(session, c.brand_id, first=start, last=last, **common)
    settled_on = last + timedelta(days=source.settlement_days + 1)
    if after.value.provisional or (after.value.status != "ok" and today < settled_on):
        return None
    before: ad_numbers.CampaignValue | None = None
    if d.expected_outcome.get("direction") in RELATIVE:
        first_before = max(start - timedelta(days=within), c.first_day)
        if first_before < start:
            before = await ad_numbers.campaign_kpi(
                session, c.brand_id, first=first_before, last=start - timedelta(days=1), **common
            )
            if before.value.provisional:
                return None
    verdict = judge(d.expected_outcome, after.value, before.value if before is not None else None)
    known = verdict["met"] is not None
    return {
        "kpi_key": kpi_key,
        "kpi_version": after.value.version,
        "direction": d.expected_outcome.get("direction"),
        "after": _shown(after),
        "before": _shown(before) if before is not None else None,
        "change_percent": verdict["change_percent"],
        "met": verdict["met"],
        "classification": after.value.classification if known else "unavailable",
        "reason": verdict["reason"],
        "data_realm": source.data_realm,
        "evaluated_on": today.isoformat(),
    }


async def evaluate_due(
    session: AsyncSession,
    ctx: OrgContext,
    integration_account_id: UUID,
    now: datetime | None = None,
) -> Evaluated:
    """Fill in the observed outcome of each executed decision on the account's campaigns
    whose days are over and whose numbers are settled."""
    now = now or datetime.now(UTC)
    account = await session.get(IntegrationAccount, integration_account_id)
    if account is None or account.data_source_id is None:
        return Evaluated(0, 0)
    source = await session.get(DataSource, account.data_source_id)
    if source is None:
        return Evaluated(0, 0)
    rows = (
        await session.execute(
            select(AdDecision, AdCampaign)
            .join(AdCampaign, AdCampaign.id == AdDecision.ad_campaign_id)
            .where(
                AdCampaign.integration_account_id == account.id,
                AdCampaign.platform_ref.is_not(None),
                AdDecision.status == "executed",
                AdDecision.evaluate_after.is_not(None),
            )
            .order_by(AdDecision.evaluate_after, AdDecision.id)
            .limit(PER_RUN)
            .with_for_update(of=AdDecision, skip_locked=True)
        )
    ).all()
    evaluated = waiting = 0
    for d, c in rows:
        today = now.astimezone(ZoneInfo(c.time_zone)).date()
        assert d.evaluate_after is not None  # noqa: S101 (in the query)
        if today < d.evaluate_after:
            waiting += 1
            continue
        observed = await _observe(session, c, d, source, today)
        if observed is None:
            waiting += 1
            continue
        d.observed_outcome, d.status = observed, "evaluated"
        await session.flush()
        body = {
            "ad_campaign_id": str(c.id),
            "kind": d.kind,
            "kpi_key": observed["kpi_key"],
            "met": observed["met"],
            "change_percent": observed["change_percent"],
            "classification": observed["classification"],
        }
        await audit.record(session, ctx, EVALUATED, "ad_decision", d.id, body)
        await outbox.emit(session, ctx, EVALUATED, "ad_decision", d.id, body, brand_id=c.brand_id)
        evaluated += 1
    return Evaluated(evaluated, waiting)
