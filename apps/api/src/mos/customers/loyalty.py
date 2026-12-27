"""Loyalty points (backlog H.2.3).

A person with ``audience.write`` sets the brand's programme: ``points_per_unit`` points for
every whole ``unit_minor`` of a live order's value (1 point per ₹100 is
``unit_minor`` 10000, ``points_per_unit`` 1), in one currency, from ``starts_on`` (the
brand's time zone); tiers by balance (the first from 0 points); and ``expiry_days``, after
which a customer's whole balance lapses when they placed no order. It can be changed at
any time (``version`` counts changes); a change applies to orders earned after it.

The ledger (``loyalty_entry``) is append-only and the balance is its sum. ``accrue`` runs
after every orders batch while the programme is active: each order of a customer earns
once, on its whole value; when it is refunded (in the same batch or later), the points it
earned are taken back in proportion (``reverse``), so a full refund takes them all; a
lapsed balance is taken whole (``expire``), and a refund of an order whose points lapsed
already takes nothing more. Sample (demo) orders never earn. A person with
``contacts.manage`` records a redemption or a correction (``adjust``, with a note); a
balance never goes below zero: a reversal takes at most what the customer still has, and
the part already spent is recorded as an ``adjust`` that gives it back (``SPENT_NOTE``).
A redemption that would take more than the balance is refused; adding points always
works. Points are recorded here and spent in the brand's own systems: nothing is paid by
software.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce import customers as commerce_customers
from mos.commerce import ingest
from mos.commerce.models import CustomerOrder, counted
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.customers.groups import brand_zone
from mos.customers.models import MAX_TIERS, LoyaltyEntry, LoyaltyProgramme
from mos.customers.referrals import CustomerBody
from mos.tenancy.models import Brand
from mos.vault import secrets

MAX_POINTS: Final = 10**12
SPENT_NOTE: Final = "Points of a refunded order that were already spent; not taken back."


class TierIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=40)
    min_points: int = Field(ge=0, le=MAX_POINTS)


class TermsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    starts_on: date
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    unit_minor: int = Field(ge=1, le=10**12, description="Order value per earning step.")
    points_per_unit: int = Field(ge=1, le=10_000)
    tiers: list[TierIn] = Field(default_factory=list, max_length=MAX_TIERS)
    expiry_days: int | None = Field(default=None, ge=30, le=3650)

    @model_validator(mode="after")
    def _tiers(self) -> "TermsIn":
        if self.tiers:
            if self.tiers[0].min_points != 0:
                raise ValueError("the first tier starts at 0 points")
            mins = [t.min_points for t in self.tiers]
            if any(b <= a for a, b in pairwise(mins)):
                raise ValueError("each tier needs more points than the one before")
            names = [t.name.strip().lower() for t in self.tiers]
            if len(set(names)) != len(names):
                raise ValueError("tier names are different")
        return self


def earned(points_per_unit: int, unit_minor: int, net_minor: int) -> int:
    return max(net_minor, 0) // unit_minor * points_per_unit


def tier_of(tiers: list[dict[str, Any]], balance: int) -> str | None:
    name = None
    for t in tiers:
        if balance >= int(t["min_points"]):
            name = str(t["name"])
    return name


async def programme(session: AsyncSession, brand_id: UUID) -> LoyaltyProgramme | None:
    found: LoyaltyProgramme | None = await session.scalar(
        select(LoyaltyProgramme).where(LoyaltyProgramme.brand_id == brand_id)
    )
    return found


async def required(session: AsyncSession, brand_id: UUID) -> LoyaltyProgramme:
    row = await programme(session, brand_id)
    if row is None:
        raise not_found("loyalty programme")
    return row


async def save(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: TermsIn
) -> tuple[LoyaltyProgramme, bool]:
    row = await programme(session, brand_id)
    created = row is None
    if row is None:
        row = LoyaltyProgramme(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            status="draft",
            version=1,
            created_by=ctx.user_id,
        )
        session.add(row)
    else:
        row.version += 1
    row.name, row.starts_on, row.currency = body.name.strip(), body.starts_on, body.currency
    row.unit_minor, row.points_per_unit = body.unit_minor, body.points_per_unit
    row.tiers = [{"name": t.name.strip(), "min_points": t.min_points} for t in body.tiers]
    row.expiry_days = body.expiry_days
    await session.flush()
    await audit.record(
        session,
        ctx,
        "loyalty_programme.saved",
        "loyalty_programme",
        row.id,
        {"brand_id": str(brand_id), "version": row.version},
    )
    await session.refresh(row)
    return row, created


async def set_status(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, status: Literal["active", "paused"]
) -> LoyaltyProgramme:
    row = await required(session, brand_id)
    if row.status == status:
        return row
    before, row.status = row.status, status
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"loyalty_programme.{status}",
        "loyalty_programme",
        row.id,
        {"brand_id": str(brand_id), "from": before},
    )
    await session.refresh(row)
    return row


@dataclass(frozen=True)
class Accrued:
    earned: int
    reversed: int
    expired: int


async def accrue(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, now: datetime | None = None
) -> Accrued:
    now = now or datetime.now(UTC)
    row = await programme(session, brand_id)
    if row is None or row.status != "active":
        return Accrued(0, 0, 0)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    start = datetime.combine(row.starts_on, time.min, brand_zone(brand)).astimezone(UTC)
    earned_n = reversed_n = expired_n = 0

    # Orders with no earn entry yet.
    new = (
        await session.scalars(
            select(CustomerOrder)
            .outerjoin(
                LoyaltyEntry,
                (LoyaltyEntry.order_id == CustomerOrder.id)
                & (LoyaltyEntry.programme_id == row.id)
                & (LoyaltyEntry.kind == "earn"),
            )
            .where(
                CustomerOrder.brand_id == brand_id,
                CustomerOrder.data_realm == "live",
                CustomerOrder.currency == row.currency,
                CustomerOrder.customer_ref.is_not(None),
                CustomerOrder.ordered_at >= start,
                CustomerOrder.ordered_at <= now,
                counted(),
                LoyaltyEntry.id.is_(None),
            )
            .order_by(CustomerOrder.ordered_at, CustomerOrder.id)
        )
    ).all()
    for order in new:
        # The whole value: refunds, in this batch too, are taken back below.
        points = earned(row.points_per_unit, row.unit_minor, order.value_minor)
        session.add(
            _entry(ctx, row, str(order.customer_ref), "earn", points, order.id, order.ordered_at)
        )
        earned_n += 1
    await session.flush()

    # Refunds after an order earned: take back in proportion. Points that lapsed already
    # (earned before the customer's last ``expire``) are gone, so they are not taken twice.
    lapsed_at: dict[str, datetime] = {
        str(ref): at
        for ref, at in (
            await session.execute(
                select(LoyaltyEntry.customer_ref, func.max(LoyaltyEntry.occurred_at))
                .where(LoyaltyEntry.programme_id == row.id, LoyaltyEntry.kind == "expire")
                .group_by(LoyaltyEntry.customer_ref)
                .order_by(LoyaltyEntry.customer_ref)
            )
        ).all()
    }
    held = (
        await session.execute(
            select(
                LoyaltyEntry.order_id,
                LoyaltyEntry.customer_ref,
                func.sum(LoyaltyEntry.points).filter(LoyaltyEntry.kind == "earn"),
                func.sum(LoyaltyEntry.points),
                func.max(LoyaltyEntry.occurred_at).filter(LoyaltyEntry.kind == "earn"),
                CustomerOrder.value_minor,
                CustomerOrder.refunded_minor,
            )
            .join(CustomerOrder, CustomerOrder.id == LoyaltyEntry.order_id)
            .where(
                LoyaltyEntry.programme_id == row.id,
                LoyaltyEntry.kind.in_(("earn", "reverse")),
                CustomerOrder.refunded_minor > 0,
            )
            .group_by(
                LoyaltyEntry.order_id,
                LoyaltyEntry.customer_ref,
                CustomerOrder.value_minor,
                CustomerOrder.refunded_minor,
            )
            .order_by(LoyaltyEntry.order_id)
        )
    ).all()
    have: dict[str, int] = {}
    for order_id, ref, earn_points, now_points, earned_at, value, refunded in held:
        gone = lapsed_at.get(str(ref))
        if gone is not None and earned_at is not None and earned_at <= gone:
            continue
        target = 0 if value == 0 else int(earn_points) * max(value - refunded, 0) // value
        if int(now_points) <= target:
            continue
        due = int(now_points) - target
        if ref not in have:
            have[ref] = await balance_of(session, row.id, ref)
        session.add(_entry(ctx, row, ref, "reverse", -due, order_id, now))
        # Never below zero: what was already spent (or lapsed) is given back.
        short = due - max(have[ref], 0)
        if short > 0:
            session.add(_entry(ctx, row, ref, "adjust", short, None, now, SPENT_NOTE))
        have[ref] = max(have[ref] - due, 0)
        reversed_n += 1

    # Balances that lapsed: no order for expiry_days.
    if row.expiry_days is not None:
        cutoff = now - timedelta(days=row.expiry_days)
        lapsed = (
            await session.execute(
                select(LoyaltyEntry.customer_ref, func.sum(LoyaltyEntry.points))
                .where(LoyaltyEntry.programme_id == row.id)
                .group_by(LoyaltyEntry.customer_ref)
                .having(
                    func.sum(LoyaltyEntry.points) > 0,
                    func.max(LoyaltyEntry.occurred_at).filter(LoyaltyEntry.kind == "earn") < cutoff,
                )
                .order_by(LoyaltyEntry.customer_ref)
            )
        ).all()
        for ref, balance in lapsed:
            session.add(_entry(ctx, row, ref, "expire", -int(balance), None, now))
            expired_n += 1
    await session.flush()
    out = Accrued(earned_n, reversed_n, expired_n)
    if any((earned_n, reversed_n, expired_n)):
        await audit.record(
            session,
            ctx,
            "loyalty.accrued",
            "loyalty_programme",
            row.id,
            {"earned": earned_n, "reversed": reversed_n, "expired": expired_n},
        )
    return out


def _entry(
    ctx: OrgContext,
    row: LoyaltyProgramme,
    ref: str,
    kind: str,
    points: int,
    order_id: UUID | None,
    at: datetime,
    note: str | None = None,
) -> LoyaltyEntry:
    return LoyaltyEntry(
        organization_id=row.organization_id,
        brand_id=row.brand_id,
        programme_id=row.id,
        customer_ref=ref,
        kind=kind,
        points=points,
        order_id=order_id,
        note=note,
        occurred_at=at,
        created_by=ctx.user_id,
    )


async def balance_of(session: AsyncSession, programme_id: UUID, ref: str) -> int:
    total = await session.scalar(
        select(func.coalesce(func.sum(LoyaltyEntry.points), 0)).where(
            LoyaltyEntry.programme_id == programme_id, LoyaltyEntry.customer_ref == ref
        )
    )
    return int(total or 0)


async def adjust(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    customer: CustomerBody,
    points: int,
    note: str,
) -> tuple[str, int]:
    """Record a redemption (negative) or a correction; the customer's reference and new
    balance. 409 ``not_enough_points`` when a redemption would go below zero; 422 for 0."""
    if points == 0:
        raise ProblemError(422, "no_points", "give a number of points other than 0")
    row = await required(session, brand_id)
    given = commerce_customers.CustomerIn(
        customer.id,
        customer.email,
        customer.phone,
        customer.default_calling_code
        or await commerce_customers.org_calling_code(session, ctx.org_id),
    )
    try:
        ref = await ingest.customer_reference(session, ctx, keyring, given, brand_id)
    except commerce_customers.CustomerError as exc:
        raise ProblemError(422, "invalid_customer", str(exc)) from None
    if ref is None:
        raise ProblemError(422, "customer_required", "give the customer's id, email or phone")
    # One adjustment at a time per customer, so two redemptions cannot both pass the check.
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"loyalty:{row.id}:{ref}", 0)))
    )
    balance = await balance_of(session, row.id, ref)
    if points < 0 and balance + points < 0:
        raise ProblemError(
            409, "not_enough_points", f"the customer has {balance} points", {"balance": balance}
        )
    session.add(_entry(ctx, row, ref, "adjust", points, None, datetime.now(UTC), note.strip()))
    await session.flush()
    await audit.record(
        session,
        ctx,
        "loyalty.adjusted",
        "loyalty_programme",
        row.id,
        {"points": points, "note": note.strip()[:200]},
    )
    return ref, balance + points


@dataclass(frozen=True)
class Balance:
    customer_ref: str
    points: int
    tier: str | None


async def balances(session: AsyncSession, brand_id: UUID, limit: int, offset: int) -> list[Balance]:
    row = await required(session, brand_id)
    rows = (
        await session.execute(
            select(LoyaltyEntry.customer_ref, func.sum(LoyaltyEntry.points).label("p"))
            .where(LoyaltyEntry.programme_id == row.id)
            .group_by(LoyaltyEntry.customer_ref)
            .having(func.sum(LoyaltyEntry.points) > 0)
            .order_by(func.sum(LoyaltyEntry.points).desc(), LoyaltyEntry.customer_ref)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [Balance(ref, int(p), tier_of(row.tiers, int(p))) for ref, p in rows]


@dataclass(frozen=True)
class Summary:
    members: int
    points_outstanding: int
    by_tier: dict[str, int]


async def summary(session: AsyncSession, brand_id: UUID) -> Summary:
    row = await required(session, brand_id)
    per = (
        (
            await session.execute(
                select(func.sum(LoyaltyEntry.points))
                .where(LoyaltyEntry.programme_id == row.id)
                .group_by(LoyaltyEntry.customer_ref)
                .having(func.sum(LoyaltyEntry.points) > 0)
            )
        )
        .scalars()
        .all()
    )
    by_tier: dict[str, int] = {str(t["name"]): 0 for t in row.tiers}
    for p in per:
        name = tier_of(row.tiers, int(p))
        if name is not None:
            by_tier[name] += 1
    return Summary(len(per), sum(int(p) for p in per), by_tier)
