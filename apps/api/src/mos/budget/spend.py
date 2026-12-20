"""Spend in the ledger (backlog 7.1.3): what ad platforms report each campaign spent.

``record`` keeps one row per ad account, campaign and day (``spend_record``), as the
platform last reported it. A later read of the same day replaces its amount, so a restated
day changes the total once and never adds to it. A day older than the source's settlement
days, counted back from the platform's own today, is confirmed; until then it is an
estimate. A read that leaves a day out changes nothing (missing is not zero), and a
confirmed day that a platform still restates keeps the new amount and is counted for
reconciliation (7.5).

What the ledger counts against a budget is in ``mos.budget.ledger.use``: for each campaign
the larger of what its reservations hold and what it has spent, so spend the product never
reserved (a campaign made on the platform, or one spending past its reservation) still
uses the budget up.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.budget.models import MAX_LIMIT_MINOR, REALMS, SpendRecord
from mos.connectors.sdk import AdSpendRead
from mos.core.db import OrgContext
from mos.outbox import service as outbox

RECORDED: Final = "budget.spend_recorded"
READ: Final = "budget.spend_read"
# A campaign runs at most a year at a time (mos.connectors.ads.MAX_DAYS).
MAX_DAYS_SHOWN: Final = 400


@dataclass(frozen=True)
class Recorded:
    new: int = 0
    changed: int = 0
    confirmed: int = 0
    # Days a platform changed after they were confirmed (reconciliation looks at these).
    restated_after_confirmed: int = 0


async def _read(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    integration_account_id: UUID,
    sync_run_id: UUID,
    out: "Recorded",
) -> None:
    """Every read of an ad account's spend is on the event stream, changed or not: the
    decisions on its campaigns are judged once their days settle (backlog 7.4.3)."""
    await outbox.emit(
        session,
        ctx,
        READ,
        "integration_account",
        integration_account_id,
        {
            "sync_run_id": str(sync_run_id),
            "new": out.new,
            "changed": out.changed,
            "confirmed": out.confirmed,
        },
        brand_id=brand_id,
    )


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    brand_id: UUID,
    integration_account_id: UUID,
    channel: str,
    realm: str,
    sync_run_id: UUID,
    settlement_days: int,
    read: AdSpendRead,
    now: datetime | None = None,
) -> Recorded:
    """Keep what one read of an ad account reported, day by day, and audit any change."""
    now = now or datetime.now(UTC)
    if realm not in REALMS:
        raise ValueError(f"unknown data realm {realm!r}")
    latest: dict[tuple[str, date], int] = {}
    for d in read.days:
        if not 0 <= d.spend_minor <= MAX_LIMIT_MINOR:
            raise ValueError(f"spend out of range: {d.spend_minor}")
        latest[(d.campaign_ref, d.day)] = d.spend_minor
    if not latest:
        await _read(session, ctx, brand_id, integration_account_id, sync_run_id, Recorded())
        return Recorded()
    days = [day for _, day in latest]
    rows = await session.scalars(
        select(SpendRecord)
        .where(
            SpendRecord.integration_account_id == integration_account_id,
            SpendRecord.day >= min(days),
            SpendRecord.day <= max(days),
        )
        .with_for_update()
    )
    found = {(r.campaign_ref, r.day): r for r in rows}
    final_before = read.today - timedelta(days=settlement_days)
    new = changed = confirmed = restated = 0
    for (campaign_ref, day), amount in latest.items():
        final = day < final_before
        row = found.get((campaign_ref, day))
        if row is None:
            session.add(
                SpendRecord(
                    organization_id=ctx.org_id,
                    brand_id=brand_id,
                    integration_account_id=integration_account_id,
                    channel=channel,
                    campaign_ref=campaign_ref,
                    day=day,
                    currency=read.currency,
                    amount_minor=amount,
                    kind="confirmed" if final else "estimated",
                    data_realm=realm,
                    sync_run_id=sync_run_id,
                    revisions=0,
                    read_at=now,
                    confirmed_at=now if final else None,
                )
            )
            new += 1
            confirmed += int(final)
            continue
        row.read_at = now
        if row.amount_minor != amount:
            if row.kind == "confirmed":
                restated += 1
            row.amount_minor = amount
            row.revisions += 1
            row.sync_run_id = sync_run_id
            changed += 1
        if final and row.kind == "estimated":
            row.kind, row.confirmed_at = "confirmed", now
            row.sync_run_id = sync_run_id
            confirmed += 1
    await session.flush()
    out = Recorded(new, changed, confirmed, restated)
    if new or changed or confirmed:
        await audit.record(
            session,
            ctx,
            RECORDED,
            "integration_account",
            integration_account_id,
            {
                "sync_run_id": str(sync_run_id),
                "currency": read.currency,
                "first_day": min(days).isoformat(),
                "last_day": max(days).isoformat(),
                "new": new,
                "changed": changed,
                "confirmed": confirmed,
                "restated_after_confirmed": restated,
            },
        )
    await _read(session, ctx, brand_id, integration_account_id, sync_run_id, out)
    return out


async def of_campaign(
    session: AsyncSession, integration_account_id: UUID, campaign_ref: str
) -> list[SpendRecord]:
    """What one campaign of an ad account spent, day by day, oldest first."""
    rows = await session.scalars(
        select(SpendRecord)
        .where(
            SpendRecord.integration_account_id == integration_account_id,
            SpendRecord.campaign_ref == campaign_ref,
        )
        .order_by(SpendRecord.day)
        .limit(MAX_DAYS_SHOWN)
    )
    return list(rows)


@dataclass(frozen=True)
class ChannelSpend:
    """What a brand's ad accounts on one channel reported spending in one currency over a run
    of days, split by kind (confirmed days no longer change; estimated ones may)."""

    channel: str
    currency: str
    confirmed_minor: int
    estimated_minor: int
    # Days with any spend recorded, and how many of them are still estimates.
    days: int
    estimated_days: int

    @property
    def total_minor(self) -> int:
        return self.confirmed_minor + self.estimated_minor


async def by_channel(
    session: AsyncSession, brand_id: UUID, first: date, last: date, *, realm: str
) -> list[ChannelSpend]:
    """Spend per channel and currency on the days ``first``..``last`` (inclusive, each
    platform day in its ad account's time zone) in one realm. A channel with nothing
    recorded is absent (missing is not zero); currencies are never added together."""
    s = SpendRecord
    confirmed = func.sum(case((s.kind == "confirmed", s.amount_minor), else_=0))
    estimated = func.sum(case((s.kind == "confirmed", 0), else_=s.amount_minor))
    rows = await session.execute(
        select(
            s.channel,
            s.currency,
            confirmed,
            estimated,
            func.count(func.distinct(s.day)),
            func.count(func.distinct(case((s.kind == "confirmed", None), else_=s.day))),
        )
        .where(
            s.brand_id == brand_id,
            s.data_realm == realm,
            s.day >= first,
            s.day <= last,
        )
        .group_by(s.channel, s.currency)
        .order_by(s.currency, s.channel)
    )
    return [
        ChannelSpend(channel, currency, int(c), int(e), int(days), int(open_days))
        for channel, currency, c, e, days, open_days in rows
    ]


@dataclass(frozen=True)
class PlatformCampaignSpend:
    integration_account_id: UUID
    campaign_ref: str
    channel: str
    currency: str
    confirmed_minor: int
    estimated_minor: int


async def by_platform_campaign(
    session: AsyncSession, brand_id: UUID, first: date, last: date, *, realm: str
) -> list[PlatformCampaignSpend]:
    """Spend per ad account, platform campaign and currency on the days ``first``..``last``
    (inclusive) in one realm, for joining to our campaigns. Absent when nothing was
    recorded (missing is not zero)."""
    s = SpendRecord
    confirmed = func.sum(case((s.kind == "confirmed", s.amount_minor), else_=0))
    estimated = func.sum(case((s.kind == "confirmed", 0), else_=s.amount_minor))
    rows = await session.execute(
        select(
            s.integration_account_id, s.campaign_ref, s.channel, s.currency, confirmed, estimated
        )
        .where(s.brand_id == brand_id, s.data_realm == realm, s.day >= first, s.day <= last)
        .group_by(s.integration_account_id, s.campaign_ref, s.channel, s.currency)
        .order_by(s.currency, s.channel, s.campaign_ref)
    )
    return [
        PlatformCampaignSpend(account, ref, channel, currency, int(c), int(e))
        for account, ref, channel, currency, c, e in rows
    ]
