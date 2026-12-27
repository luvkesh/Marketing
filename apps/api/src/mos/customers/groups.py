"""Customer groups: snapshots made from the brand's orders (backlog H.1.1, H.1.2).

A person with ``audience.write`` asks for a snapshot of a brand: the orders placed in the
window (``window_days`` days up to and including ``as_of``, days in the brand's time
zone), in one currency (the organization's default unless given) and one data realm.
Orders are counted per customer reference after refunds; an order with no customer,
another currency, or refunded in full is left out and counted by reason. The scores and
groups come from ``mos.customers.rfm``. With no orders, or fewer customers than
``rfm.MIN_CUSTOMERS``, the snapshot is ``unavailable`` with the reason and has no members:
missing is never zero (constraint 6).

A snapshot is never changed. Each is audited (``customer_groups.snapshot_made``).
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce.models import CustomerOrder, counted
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.money import CurrencyCode
from mos.customers import rfm
from mos.customers.models import (
    MAX_WINDOW_DAYS,
    MIN_WINDOW_DAYS,
    CustomerGroupMember,
    CustomerGroupSnapshot,
)
from mos.tenancy.models import Brand, Organization

SNAPSHOT_MADE: Final = "customer_groups.snapshot_made"
MAX_MEMBERS_PAGE: Final = 500


class SnapshotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of: date | None = Field(
        default=None, description="The last day counted; yesterday in the brand's time zone."
    )
    window_days: int = Field(default=365, ge=MIN_WINDOW_DAYS, le=MAX_WINDOW_DAYS)
    currency: CurrencyCode | None = Field(
        default=None, description="An ISO 4217 code; the organization's default if left out."
    )
    data_realm: Literal["live", "demo"] = "live"


@dataclass
class _Acc:
    newest: datetime
    orders: int = 0
    value_minor: int = 0


def brand_zone(brand: Brand) -> ZoneInfo:
    try:
        return ZoneInfo(brand.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ProblemError(
            422, "invalid_timezone", f"the brand's time zone {brand.timezone!r} is not known"
        ) from None


def empty_groups() -> dict[str, dict[str, int]]:
    return {g: {"customers": 0, "orders": 0, "value_minor": 0} for g in rfm.GROUP_KEYS}


async def make(
    session: AsyncSession, ctx: OrgContext, brand_id: Any, body: SnapshotIn
) -> CustomerGroupSnapshot:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    zone = brand_zone(brand)
    today = datetime.now(zone).date()
    if body.as_of is not None and body.as_of > today:
        raise ProblemError(422, "as_of_in_future", "the last day counted cannot be after today")
    as_of = body.as_of or (today - timedelta(days=1))
    currency = body.currency
    if currency is None:
        org = await session.get(Organization, ctx.org_id)
        currency = org.default_currency if org else "INR"
    first_day = as_of - timedelta(days=body.window_days - 1)
    start = datetime.combine(first_day, time.min, zone).astimezone(UTC)
    end = datetime.combine(as_of + timedelta(days=1), time.min, zone).astimezone(UTC)

    rows = (
        await session.execute(
            select(
                CustomerOrder.customer_ref,
                CustomerOrder.currency,
                CustomerOrder.value_minor,
                CustomerOrder.refunded_minor,
                CustomerOrder.ordered_at,
            )
            .where(
                CustomerOrder.brand_id == brand_id,
                CustomerOrder.data_realm == body.data_realm,
                CustomerOrder.ordered_at >= start,
                CustomerOrder.ordered_at < end,
                counted(),
            )
            .order_by(CustomerOrder.ordered_at, CustomerOrder.id)
        )
    ).all()

    left_out = {"no_customer": 0, "other_currency": 0, "refunded": 0}
    acc: dict[str, _Acc] = {}
    for ref, cur, value, refunded, at in rows:
        if ref is None:
            left_out["no_customer"] += 1
        elif cur != currency:
            left_out["other_currency"] += 1
        elif value - refunded <= 0 and value > 0:
            left_out["refunded"] += 1
        else:
            a = acc.setdefault(ref, _Acc(newest=at))
            a.newest = max(a.newest, at)
            a.orders += 1
            a.value_minor += value - refunded

    stats = [
        rfm.CustomerStats(
            customer_ref=ref,
            recency_days=(as_of - a.newest.astimezone(zone).date()).days,
            frequency=a.orders,
            value_minor=a.value_minor,
        )
        for ref, a in sorted(acc.items())
    ]
    scored = rfm.score(stats)
    groups = empty_groups()
    reason: str | None = None
    if not stats:
        reason = "no orders with a customer in this window and currency"
    elif scored is None:
        reason = f"fewer than {rfm.MIN_CUSTOMERS} customers in this window and currency"
    else:
        for s in scored:
            g = groups[s.group]
            g["customers"] += 1
            g["orders"] += s.stats.frequency
            g["value_minor"] += s.stats.value_minor

    snapshot = CustomerGroupSnapshot(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        as_of=as_of,
        window_days=body.window_days,
        currency=currency,
        data_realm=body.data_realm,
        rule_version=rfm.VERSION,
        status="unavailable" if reason else "ready",
        reason=reason,
        customers=len(stats),
        orders=sum(a.orders for a in acc.values()),
        left_out_orders=sum(left_out.values()),
        left_out=left_out,
        groups=groups,
        created_by=ctx.user_id,
    )
    session.add(snapshot)
    await session.flush()
    for s in scored or []:
        session.add(
            CustomerGroupMember(
                organization_id=ctx.org_id,
                brand_id=brand_id,
                snapshot_id=snapshot.id,
                customer_ref=s.stats.customer_ref,
                recency_days=s.stats.recency_days,
                frequency=s.stats.frequency,
                value_minor=s.stats.value_minor,
                r_score=s.r,
                f_score=s.f,
                m_score=s.m,
                group_key=s.group,
            )
        )
    await session.flush()
    await audit.record(
        session,
        ctx,
        SNAPSHOT_MADE,
        "customer_group_snapshot",
        snapshot.id,
        {
            "brand_id": str(brand_id),
            "as_of": as_of.isoformat(),
            "window_days": body.window_days,
            "currency": currency,
            "data_realm": body.data_realm,
            "rule_version": rfm.VERSION,
            "status": snapshot.status,
            "customers": snapshot.customers,
        },
    )
    await session.refresh(snapshot)
    return snapshot


async def listed(
    session: AsyncSession, brand_id: Any, limit: int = 20
) -> list[CustomerGroupSnapshot]:
    return list(
        (
            await session.scalars(
                select(CustomerGroupSnapshot)
                .where(CustomerGroupSnapshot.brand_id == brand_id)
                .order_by(CustomerGroupSnapshot.created_at.desc(), CustomerGroupSnapshot.id.desc())
                .limit(limit)
            )
        ).all()
    )


async def get(session: AsyncSession, brand_id: Any, snapshot_id: Any) -> CustomerGroupSnapshot:
    row = await session.get(CustomerGroupSnapshot, snapshot_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("customer group snapshot")
    return row


async def members(
    session: AsyncSession,
    brand_id: Any,
    snapshot_id: Any,
    group: str | None,
    limit: int,
    offset: int,
) -> tuple[int, list[CustomerGroupMember]]:
    """A page of a snapshot's members, highest value first; with the total count."""
    await get(session, brand_id, snapshot_id)
    where = [CustomerGroupMember.snapshot_id == snapshot_id]
    if group is not None:
        where.append(CustomerGroupMember.group_key == group)
    count = select(func.count()).select_from(CustomerGroupMember).where(*where)
    total = await session.scalar(count)
    rows = (
        await session.scalars(
            select(CustomerGroupMember)
            .where(*where)
            .order_by(
                CustomerGroupMember.value_minor.desc(),
                CustomerGroupMember.customer_ref,
            )
            .limit(min(limit, MAX_MEMBERS_PAGE))
            .offset(offset)
        )
    ).all()
    return int(total or 0), list(rows)
