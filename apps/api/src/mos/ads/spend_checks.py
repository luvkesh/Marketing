"""Daily spend checks (backlog 7.5.1, P7 exit criterion 2).

After every read of an ad account's spend, each day it read is checked: what the platform
reported the account's campaigns spent that day against what the product's reservations
allowed them (``spend_check``, one row per account and day). A campaign is allowed, on a
day, the most its reservations may come to that day by the ledger's own rules
(``mos.budget.ledger.weigh``: a budget change replaces the earlier reservations from its
``replaces_from``; one the platform has not said it ran counts whichever way is larger).
Past the day itself, a campaign may not spend more in all its days so far than its
reservations allow over them (a total budget, or a month's), so a day that takes it past
that is over by what it adds. A campaign the product never reserved for (made on the
platform) is allowed nothing.

A day over by more than the organization's threshold for its currency, both the amount
and the percent of what was allowed (``spend_alert_threshold``; ``DEFAULT`` when none is
set), raises one alert: audited, and ``ads.spend_discrepancy`` on the brand's event
stream; the brand's home lists it until a person acknowledges it. A later read of the day
updates its numbers (estimated, then confirmed) but never alerts again. An alert also
lowers autonomy one level for the paid actions on the account's channel
(``mos.governance.demotion``, backlog 8.4.2).

The day the account was connected and the days before it are not checked: the product
saw only part of them.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import MAX_THRESHOLD_PERCENT, SpendAlertThreshold, SpendCheck
from mos.audit import service as audit
from mos.budget import ledger, periods
from mos.budget.exposure import Exposure, stored
from mos.budget.models import BudgetReservation, SpendRecord
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.money import exponent
from mos.governance import demotion
from mos.governance.catalog import ACTION_TYPES
from mos.governance.models import ActionRequest
from mos.integrations.models import IntegrationAccount
from mos.outbox import service as outbox

DISCREPANCY: Final = "ads.spend_discrepancy"
ACKNOWLEDGED: Final = "ads.spend_discrepancy_acknowledged"
THRESHOLD_SET: Final = "ads.spend_threshold_set"
# What a spend discrepancy demotes: the paid actions that spend or change spending; a
# safety action (``ads.pause``) stays as it was, so stopping is never slowed.
PAID_ACTIONS: Final = tuple(
    k
    for k, a in ACTION_TYPES.items()
    if "paid_media" in a.departments and a.financial and not a.safety
)
# Days looked at when a check is not for one read (the newest month).
LOOKBACK_DAYS: Final = 31


@dataclass(frozen=True)
class Threshold:
    amount_minor: int
    percent: int
    default: bool = False

    def passed(self, over_minor: int, allowed_minor: int) -> bool:
        """Over by more than the amount, and by more than the percent of what was allowed
        (spend that was allowed nothing is past any percent)."""
        if over_minor <= self.amount_minor:
            return False
        return allowed_minor == 0 or over_minor * 100 > self.percent * allowed_minor

    def as_json(self) -> dict[str, Any]:
        return {"amount_minor": self.amount_minor, "percent": self.percent}


def default(currency: str) -> Threshold:
    """One unit of the currency and 1%: rounding never alerts, real overspend does."""
    return Threshold(10 ** exponent(currency), 1, default=True)


async def threshold(session: AsyncSession, currency: str) -> Threshold:
    row = await session.scalar(
        select(SpendAlertThreshold).where(SpendAlertThreshold.currency == currency)
    )
    if row is None:
        return default(currency)
    return Threshold(row.amount_minor, row.percent)


async def thresholds(session: AsyncSession) -> list[SpendAlertThreshold]:
    rows = await session.scalars(select(SpendAlertThreshold).order_by(SpendAlertThreshold.currency))
    return list(rows)


async def set_threshold(
    session: AsyncSession, ctx: OrgContext, currency: str, amount_minor: int, percent: int
) -> SpendAlertThreshold:
    """Set the organization's threshold for one currency (audited)."""
    if ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person sets an alert threshold")
    if not 0 <= percent <= MAX_THRESHOLD_PERCENT:
        raise ProblemError(422, "validation_failed", "percent is from 0 to 1000")
    row = await session.scalar(
        select(SpendAlertThreshold)
        .where(SpendAlertThreshold.currency == currency)
        .with_for_update()
    )
    before = None if row is None else {"amount_minor": row.amount_minor, "percent": row.percent}
    if row is None:
        row = SpendAlertThreshold(
            organization_id=ctx.org_id,
            currency=currency,
            amount_minor=amount_minor,
            percent=percent,
            updated_by=ctx.user_id,
        )
        session.add(row)
    else:
        row.amount_minor, row.percent, row.updated_by = amount_minor, percent, ctx.user_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        THRESHOLD_SET,
        "spend_alert_threshold",
        row.id,
        {"currency": currency, "before": before, "amount_minor": amount_minor, "percent": percent},
    )
    return row


# What a campaign's reservations allow.


@dataclass(frozen=True)
class _Reserved:
    seq: int
    status: str
    applied: bool
    exposure: Exposure | None
    replaces_from: date | None


def _entries(rows: list[_Reserved], window: periods.Window) -> list[ledger.Entry] | None:
    """The reservations as the ledger weighs them over ``window``; None when one of them
    no longer says which days it covers (made before migration 0089)."""
    out = []
    for r in rows:
        if r.exposure is None:
            return None
        amount = r.exposure.most_in(window, r.exposure.time_zone)
        out.append(ledger.Entry(r.seq, r.status, r.applied, amount, r.exposure, r.replaces_from))
    return out


def allowed(rows: list[_Reserved], first: date, last: date) -> int | None:
    """The most the reservations allow from ``first`` to ``last`` (included)."""
    if not rows:
        return 0
    window = periods.Window(first, last + timedelta(days=1))
    entries = _entries(rows, window)
    if entries is None:
        return None
    zone = entries[0].exposure.time_zone if entries[0].exposure else "UTC"
    return ledger.weigh(entries, window, zone).counted_minor


def over_on(rows: list[_Reserved], spent: dict[date, int], day: date) -> tuple[int | None, int]:
    """What one campaign was allowed on ``day`` and what it spent past that: the day's own
    excess, or what the day added to its excess over all its days so far."""
    on_day = allowed(rows, day, day)
    reported = spent.get(day, 0)
    if on_day is None:
        return None, 0
    excess = max(0, reported - on_day)
    if rows:
        first = min(r.exposure.first_day for r in rows if r.exposure is not None)
        if first < day:
            before = sum(v for d, v in spent.items() if first <= d < day)
            upto = allowed(rows, first, day) or 0
            upto_before = allowed(rows, first, day - timedelta(days=1)) or 0
            added = max(0, before + reported - upto) - max(0, before - upto_before)
            excess = max(excess, added)
    return on_day, min(reported, excess)


async def _reservations(
    session: AsyncSession, account: IntegrationAccount, refs: set[str], now: datetime
) -> dict[str, list[_Reserved]]:
    """Each campaign's reservations, one per gateway request (a request is held in every
    budget around it), oldest first."""
    if not refs:
        return {}
    found = await session.execute(
        select(
            BudgetReservation.campaign_ref,
            BudgetReservation.action_request_id,
            BudgetReservation.seq,
            BudgetReservation.status,
            BudgetReservation.applied_at,
            BudgetReservation.exposure,
            BudgetReservation.replaces_from,
        )
        .join(ActionRequest, ActionRequest.id == BudgetReservation.action_request_id)
        .where(
            BudgetReservation.campaign_ref.in_(refs),
            ActionRequest.brand_id == account.brand_id,
            ActionRequest.channel == account.channel,
            ledger.counting(now),
        )
        .order_by(BudgetReservation.seq)
    )
    seen: set[UUID] = set()
    out: dict[str, list[_Reserved]] = defaultdict(list)
    for ref, request_id, seq, status, applied_at, raw, replaces_from in found:
        if request_id in seen:
            continue
        seen.add(request_id)
        out[str(ref)].append(
            _Reserved(int(seq), status, applied_at is not None, stored(raw), replaces_from)
        )
    return out


# Checking an account's days.


@dataclass(frozen=True)
class Checked:
    days: int
    alerted: int


async def check(
    session: AsyncSession,
    ctx: OrgContext,
    integration_account_id: UUID,
    *,
    sync_run_id: UUID | None = None,
    now: datetime | None = None,
) -> Checked:
    """Check the days one read of the account recorded (``sync_run_id``), or its newest
    month, and alert once for each day past the threshold."""
    now = now or datetime.now(UTC)
    account = await session.get(IntegrationAccount, integration_account_id)
    if account is None:
        return Checked(0, 0)
    first_checked = account.connected_at.astimezone(UTC).date() + timedelta(days=1)
    if sync_run_id is not None:
        q = select(SpendRecord.day).where(
            SpendRecord.integration_account_id == account.id,
            SpendRecord.sync_run_id == sync_run_id,
        )
    else:
        q = select(SpendRecord.day).where(
            SpendRecord.integration_account_id == account.id,
            SpendRecord.day >= now.date() - timedelta(days=LOOKBACK_DAYS),
        )
    days = sorted({d for d in await session.scalars(q.distinct()) if d >= first_checked})
    if not days:
        return Checked(0, 0)
    records = list(
        await session.scalars(
            select(SpendRecord).where(
                SpendRecord.integration_account_id == account.id,
                SpendRecord.day <= days[-1],
            )
        )
    )
    spent: dict[str, dict[date, int]] = defaultdict(dict)
    for r in records:
        spent[r.campaign_ref][r.day] = r.amount_minor
    reserved = await _reservations(session, account, set(spent), now)
    existing = {
        c.day: c
        for c in await session.scalars(
            select(SpendCheck)
            .where(SpendCheck.integration_account_id == account.id, SpendCheck.day.in_(days))
            .with_for_update()
        )
    }
    alerted = 0
    for day in days:
        on_day = [r for r in records if r.day == day]
        currency, realm = on_day[0].currency, on_day[0].data_realm
        limit = await threshold(session, currency)
        campaigns: list[dict[str, Any]] = []
        for r in sorted(on_day, key=lambda x: x.campaign_ref):
            rows = reserved.get(r.campaign_ref, [])
            allowed_minor, over_minor = over_on(rows, spent[r.campaign_ref], day)
            campaigns.append(
                {
                    "campaign_ref": r.campaign_ref,
                    "reported_minor": r.amount_minor,
                    # None: a reservation no longer says which days it covers.
                    "allowed_minor": allowed_minor,
                    "over_minor": over_minor,
                    "reserved": bool(rows),
                    "kind": r.kind,
                }
            )
        reported = sum(c["reported_minor"] for c in campaigns)
        allowed_total = sum(c["allowed_minor"] or 0 for c in campaigns)
        over = sum(c["over_minor"] for c in campaigns)
        kind = "confirmed" if all(r.kind == "confirmed" for r in on_day) else "estimated"
        row = existing.get(day)
        if row is None:
            row = SpendCheck(
                organization_id=ctx.org_id,
                brand_id=account.brand_id,
                integration_account_id=account.id,
                channel=account.channel,
                day=day,
                data_realm=realm,
            )
            session.add(row)
        row.currency, row.kind, row.campaigns = currency, kind, campaigns
        row.reported_minor, row.allowed_minor, row.over_minor = reported, allowed_total, over
        row.threshold, row.sync_run_id, row.checked_at = limit.as_json(), sync_run_id, now
        await session.flush()
        if row.alerted_at is None and limit.passed(over, allowed_total):
            row.alerted_at = now
            await _alert(session, ctx, account, row)
            alerted += 1
    return Checked(len(days), alerted)


async def _alert(
    session: AsyncSession, ctx: OrgContext, account: IntegrationAccount, row: SpendCheck
) -> None:
    data = {
        "spend_check_id": str(row.id),
        "day": row.day.isoformat(),
        "currency": row.currency,
        "reported_minor": row.reported_minor,
        "allowed_minor": row.allowed_minor,
        "over_minor": row.over_minor,
        "kind": row.kind,
        "threshold": row.threshold,
        "campaign_refs": [c["campaign_ref"] for c in row.campaigns if c["over_minor"] > 0],
    }
    await audit.record(session, ctx, DISCREPANCY, "integration_account", account.id, data)
    await outbox.emit(
        session,
        ctx,
        DISCREPANCY,
        "integration_account",
        account.id,
        data,
        brand_id=account.brand_id,
    )
    # AUTONOMY_POLICY.md §7: the paid actions on this channel drop one level, once per day
    # alerted (backlog 8.4.2).
    over = f"{row.over_minor} minor units of {row.currency}"
    await demotion.demote(
        session,
        ctx.org_id,
        account.brand_id,
        demotion.Trigger(
            "spend_discrepancy",
            f"spend_check:{row.id}",
            f"{account.channel} spend on {row.day.isoformat()} was over what was allowed by {over}",
            (f"integration_account:{account.id}",),
        ),
        demotion.places(PAID_ACTIONS, account.channel),
    )


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    integration_account_id: UUID | None = None,
    open_alerts: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> list[SpendCheck]:
    """Newest day first."""
    q = select(SpendCheck).where(SpendCheck.brand_id == brand_id)
    if integration_account_id is not None:
        q = q.where(SpendCheck.integration_account_id == integration_account_id)
    if open_alerts:
        q = q.where(SpendCheck.alerted_at.is_not(None), SpendCheck.acknowledged_at.is_(None))
    rows = await session.scalars(
        q.order_by(SpendCheck.day.desc(), SpendCheck.id).limit(limit).offset(offset)
    )
    return list(rows)


async def acknowledge(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, check_id: UUID, note: str
) -> SpendCheck:
    """A person has looked at the alert (with what they found or did)."""
    if ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person acknowledges an alert")
    row = await session.get(SpendCheck, check_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("spend check")
    if row.alerted_at is None:
        raise ProblemError(409, "not_alerted", "this day raised no alert")
    if row.acknowledged_at is not None:
        raise ProblemError(409, "already_acknowledged", "someone acknowledged this alert")
    row.acknowledged_at, row.acknowledged_by, row.acknowledgement = (
        datetime.now(UTC),
        ctx.user_id,
        note,
    )
    await session.flush()
    await audit.record(
        session,
        ctx,
        ACKNOWLEDGED,
        "spend_check",
        row.id,
        {"day": row.day.isoformat(), "over_minor": row.over_minor, "note": note},
    )
    return row
