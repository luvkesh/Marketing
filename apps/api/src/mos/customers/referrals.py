"""Referral programmes, codes and referred orders (backlog H.2.1, H.2.2).

A person with ``audience.write`` drafts a programme for a brand: what the inviter and the
friend get (a fixed amount in minor units, or a percent of the order after refunds in
basis points, each with an optional cap), the smallest order that counts, whether only a
friend's first order counts, the days a reward waits before it is confirmed, and the dates
(days in the brand's time zone). Its terms change only while it is a draft; it is then
activated and later ended. Rewards are recorded, never paid by software.

A person with ``contacts.manage`` issues a customer's code: their customer reference is
computed from the id, email address or phone number given (as an order naming them would
get it) and the address is not kept. The same customer gets the same code; codes are eight
characters from an alphabet without look-alike characters, made with ``secrets``.

Orders arrive with the code the customer used (the signed orders API, ``referral_code``).
``match`` gives each such live order (never a sample one) a ``referral`` once: refused
with the reason (an unknown or revoked code, outside the programme's dates or not active,
that is a draft or ended programme; another currency, no customer, the inviter
themselves, not the friend's first order, the friend already referred, below the smallest
order), or pending with the rewards computed in code. ``settle`` then
recomputes pending rewards on the order's value after refunds, cancels them when the order
was refunded below the smallest order, and confirms them once ``confirm_after`` passed.
Confirmed rewards never change. Both run after each orders batch and on request.
"""

import secrets as random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce import customers as commerce_customers
from mos.commerce import ingest
from mos.commerce.models import CustomerOrder, counted
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.customers.groups import brand_zone
from mos.customers.models import (
    MAX_BASIS_POINTS,
    MAX_HOLD_DAYS,
    Referral,
    ReferralCode,
    ReferralProgramme,
)
from mos.tenancy.models import Brand
from mos.vault import secrets

ALPHABET: Final = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH: Final = 8
MAX_MINOR: Final = 10**15
RewardKind = Literal["fixed", "percent"]


class RewardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: RewardKind
    value: int = Field(
        ge=0, le=MAX_MINOR, description="fixed: minor units; percent: basis points (1000 = 10%)."
    )
    cap_minor: int | None = Field(default=None, ge=0, le=MAX_MINOR)

    @model_validator(mode="after")
    def _percent_range(self) -> "RewardIn":
        if self.kind == "percent" and self.value > MAX_BASIS_POINTS:
            raise ValueError("a percent reward is at most 10000 basis points (100%)")
        return self


class ProgrammeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    starts_on: date
    ends_on: date | None = None
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    inviter_reward: RewardIn
    friend_reward: RewardIn
    min_order_minor: int = Field(default=0, ge=0, le=MAX_MINOR)
    first_order_only: bool = True
    hold_days: int = Field(default=14, ge=0, le=MAX_HOLD_DAYS)

    @model_validator(mode="after")
    def _dates(self) -> "ProgrammeIn":
        if self.ends_on is not None and self.ends_on < self.starts_on:
            raise ValueError("ends_on is on or after starts_on")
        if not self.name.strip():
            raise ValueError("a programme needs a name")
        return self


class CustomerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=30)
    default_calling_code: str | None = Field(
        default=None,
        pattern=r"^[1-9][0-9]{0,2}$",
        description="For a phone number without its country code; the organization's "
        "country's code when not given.",
    )


# --- rewards (pure) ----------------------------------------------------------------------------


def reward(kind: str, value: int, cap: int | None, net_minor: int) -> int:
    """A reward in minor units for an order worth ``net_minor`` after refunds; percent
    rewards round down to the whole minor unit."""
    amount = value if kind == "fixed" else net_minor * value // MAX_BASIS_POINTS
    return amount if cap is None else min(amount, cap)


# --- programmes -----------------------------------------------------------------------------


def _terms(row: ReferralProgramme, body: ProgrammeIn) -> None:
    row.name = body.name.strip()
    row.starts_on, row.ends_on, row.currency = body.starts_on, body.ends_on, body.currency
    row.inviter_reward_kind = body.inviter_reward.kind
    row.inviter_reward_value = body.inviter_reward.value
    row.inviter_reward_cap_minor = body.inviter_reward.cap_minor
    row.friend_reward_kind = body.friend_reward.kind
    row.friend_reward_value = body.friend_reward.value
    row.friend_reward_cap_minor = body.friend_reward.cap_minor
    row.min_order_minor = body.min_order_minor
    row.first_order_only = body.first_order_only
    row.hold_days = body.hold_days


async def _flush_named(session: AsyncSession) -> None:
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "name_taken", "the brand already has a programme with this name"
        ) from None


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: ProgrammeIn
) -> ReferralProgramme:
    row = ReferralProgramme(
        organization_id=ctx.org_id, brand_id=brand_id, status="draft", created_by=ctx.user_id
    )
    _terms(row, body)
    session.add(row)
    await _flush_named(session)
    await audit.record(
        session,
        ctx,
        "referral_programme.created",
        "referral_programme",
        row.id,
        {"brand_id": str(brand_id), "name": row.name},
    )
    return row


async def get(session: AsyncSession, brand_id: UUID, programme_id: UUID) -> ReferralProgramme:
    row = await session.get(ReferralProgramme, programme_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("referral programme")
    return row


async def listed(session: AsyncSession, brand_id: UUID) -> list[ReferralProgramme]:
    return list(
        (
            await session.scalars(
                select(ReferralProgramme)
                .where(ReferralProgramme.brand_id == brand_id)
                .order_by(ReferralProgramme.created_at.desc(), ReferralProgramme.id.desc())
            )
        ).all()
    )


async def update(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, programme_id: UUID, body: ProgrammeIn
) -> ReferralProgramme:
    row = await get(session, brand_id, programme_id)
    if row.status != "draft":
        raise ProblemError(
            409, "programme_not_draft", "a programme's terms change only while it is a draft"
        )
    _terms(row, body)
    row.version += 1
    await _flush_named(session)
    await audit.record(
        session,
        ctx,
        "referral_programme.updated",
        "referral_programme",
        row.id,
        {"brand_id": str(brand_id), "version": row.version},
    )
    return row


NEXT: Final = {"draft": {"active"}, "active": {"ended"}, "ended": set[str]()}


async def set_status(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    programme_id: UUID,
    status: Literal["active", "ended"],
) -> ReferralProgramme:
    row = await get(session, brand_id, programme_id)
    if status not in NEXT[row.status]:
        raise ProblemError(
            409, "invalid_transition", f"a programme that is {row.status} cannot become {status}"
        )
    before, row.status = row.status, status
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"referral_programme.{'activated' if status == 'active' else 'ended'}",
        "referral_programme",
        row.id,
        {"brand_id": str(brand_id), "from": before},
    )
    return row


# --- codes -----------------------------------------------------------------------------------


def new_code() -> str:
    return "".join(random.choice(ALPHABET) for _ in range(CODE_LENGTH))


async def issue_code(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    programme_id: UUID,
    customer: CustomerBody,
) -> tuple[ReferralCode, bool]:
    """The customer's code in the programme, made the first time; True when made now."""
    programme = await get(session, brand_id, programme_id)
    if programme.status == "ended":
        raise ProblemError(409, "programme_ended", "an ended programme issues no codes")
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
    found = await session.scalar(
        select(ReferralCode).where(
            ReferralCode.programme_id == programme_id, ReferralCode.customer_ref == ref
        )
    )
    if found is not None:
        return found, False
    for _ in range(5):
        row = ReferralCode(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            programme_id=programme_id,
            code=new_code(),
            customer_ref=ref,
            status="active",
            created_by=ctx.user_id,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError:
            continue
        await audit.record(
            session,
            ctx,
            "referral_code.issued",
            "referral_code",
            row.id,
            {"brand_id": str(brand_id), "programme_id": str(programme_id)},
        )
        await session.refresh(row)
        return row, True
    raise ProblemError(503, "code_unavailable", "no free code was found; try again")


async def codes(
    session: AsyncSession, brand_id: UUID, programme_id: UUID, limit: int, offset: int
) -> list[ReferralCode]:
    await get(session, brand_id, programme_id)
    return list(
        (
            await session.scalars(
                select(ReferralCode)
                .where(ReferralCode.programme_id == programme_id)
                .order_by(ReferralCode.created_at, ReferralCode.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )


# --- matching and settling ----------------------------------------------------------------------


@dataclass(frozen=True)
class Matched:
    matched: int
    refused: int
    confirmed: int
    cancelled: int


def _net(order: CustomerOrder) -> int:
    return order.value_minor - order.refunded_minor


async def _refusal(
    session: AsyncSession,
    order: CustomerOrder,
    code: ReferralCode | None,
    programme: ReferralProgramme | None,
    zone: ZoneInfo,
) -> str | None:
    if code is None or programme is None:
        return "unknown_code"
    if code.status != "active":
        return "code_revoked"
    day = order.ordered_at.astimezone(zone).date()
    if (
        programme.status != "active"
        or day < programme.starts_on
        or (programme.ends_on is not None and day > programme.ends_on)
    ):
        return "outside_programme"
    if order.currency != programme.currency:
        return "other_currency"
    if order.customer_ref is None:
        return "no_customer"
    if order.customer_ref == code.customer_ref:
        return "self_referral"
    if programme.first_order_only:
        earlier = await session.scalar(
            select(func.count())
            .select_from(CustomerOrder)
            .where(
                CustomerOrder.brand_id == order.brand_id,
                CustomerOrder.data_realm == order.data_realm,
                CustomerOrder.customer_ref == order.customer_ref,
                CustomerOrder.ordered_at < order.ordered_at,
                counted(),
            )
        )
        if earlier:
            return "not_first_order"
    already = await session.scalar(
        select(func.count())
        .select_from(Referral)
        .join(ReferralCode, ReferralCode.id == Referral.code_id)
        .where(
            ReferralCode.programme_id == programme.id,
            Referral.friend_ref == order.customer_ref,
            Referral.status != "refused",
        )
    )
    if already:
        return "already_referred"
    if _net(order) < programme.min_order_minor:
        return "below_minimum"
    return None


async def match(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> Matched:
    """Give every order with a referral code and no referral yet its referral, oldest
    first, then settle the brand's pending referrals."""
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    zone = brand_zone(brand)
    orders = (
        await session.scalars(
            select(CustomerOrder)
            .outerjoin(Referral, Referral.order_id == CustomerOrder.id)
            .where(
                CustomerOrder.brand_id == brand_id,
                # Sample (demo) orders never become referrals.
                CustomerOrder.data_realm == "live",
                CustomerOrder.referral_code.is_not(None),
                counted(),
                Referral.id.is_(None),
            )
            .order_by(CustomerOrder.ordered_at, CustomerOrder.id)
        )
    ).all()
    matched = refused = 0
    for order in orders:
        code = await session.scalar(
            select(ReferralCode).where(
                ReferralCode.brand_id == brand_id, ReferralCode.code == order.referral_code
            )
        )
        programme = (
            None if code is None else await session.get(ReferralProgramme, code.programme_id)
        )
        why = await _refusal(session, order, code, programme, zone)
        net = _net(order)
        row = Referral(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            order_id=order.id,
            code=str(order.referral_code),
            code_id=None if code is None else code.id,
            status="refused" if why else "pending",
            reason=why,
            friend_ref=order.customer_ref,
            ordered_at=order.ordered_at,
            currency=order.currency,
            order_net_minor=net,
        )
        if why is None and programme is not None:
            _rewards(row, programme, net)
            row.confirm_after = order.ordered_at + timedelta(days=programme.hold_days)
            matched += 1
        else:
            refused += 1
        session.add(row)
        # One order at a time: a later order of the same friend sees this one.
        await session.flush()
    confirmed, cancelled = await settle(session, brand_id, datetime.now(UTC))
    out = Matched(matched, refused, confirmed, cancelled)
    if any((matched, refused, confirmed, cancelled)):
        await audit.record(
            session,
            ctx,
            "referrals.matched",
            "brand",
            brand_id,
            {
                "matched": matched,
                "refused": refused,
                "confirmed": confirmed,
                "cancelled": cancelled,
            },
        )
    return out


def _rewards(row: Referral, programme: ReferralProgramme, net: int) -> None:
    row.inviter_reward_minor = reward(
        programme.inviter_reward_kind,
        programme.inviter_reward_value,
        programme.inviter_reward_cap_minor,
        net,
    )
    row.friend_reward_minor = reward(
        programme.friend_reward_kind,
        programme.friend_reward_value,
        programme.friend_reward_cap_minor,
        net,
    )


async def settle(session: AsyncSession, brand_id: UUID, now: datetime) -> tuple[int, int]:
    """Pending referrals: rewards follow refunds until confirmed; (confirmed, cancelled)."""
    rows = (
        await session.execute(
            select(Referral, CustomerOrder, ReferralProgramme)
            .join(CustomerOrder, CustomerOrder.id == Referral.order_id)
            .join(ReferralCode, ReferralCode.id == Referral.code_id)
            .join(ReferralProgramme, ReferralProgramme.id == ReferralCode.programme_id)
            .where(Referral.brand_id == brand_id, Referral.status == "pending")
            .order_by(Referral.ordered_at, Referral.id)
        )
    ).all()
    confirmed = cancelled = 0
    for referral, order, programme in rows:
        net = _net(order)
        referral.order_net_minor = net
        if net <= 0 or net < programme.min_order_minor:
            referral.status, referral.reason = "cancelled", "refunded"
            referral.inviter_reward_minor = referral.friend_reward_minor = 0
            referral.settled_at = now
            cancelled += 1
            continue
        _rewards(referral, programme, net)
        if referral.confirm_after is not None and now >= referral.confirm_after:
            referral.status, referral.settled_at = "confirmed", now
            confirmed += 1
    await session.flush()
    return confirmed, cancelled


async def referrals(
    session: AsyncSession,
    brand_id: UUID,
    programme_id: UUID | None,
    status: str | None,
    limit: int,
    offset: int,
) -> list[Referral]:
    stmt = select(Referral).where(Referral.brand_id == brand_id)
    if programme_id is not None:
        stmt = stmt.join(ReferralCode, ReferralCode.id == Referral.code_id).where(
            ReferralCode.programme_id == programme_id
        )
    if status is not None:
        stmt = stmt.where(Referral.status == status)
    return list(
        (
            await session.scalars(
                stmt.order_by(Referral.ordered_at.desc(), Referral.id.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )


@dataclass(frozen=True)
class Totals:
    orders: int
    revenue_minor: int
    reward_cost_minor: int
    statuses: dict[str, int]


async def totals(session: AsyncSession, brand_id: UUID, programme_id: UUID) -> Totals:
    """Referred orders that count (pending and confirmed), their value after refunds and
    the rewards they earned, by the programme's currency."""
    await get(session, brand_id, programme_id)
    rows: Sequence[Any] = (
        await session.execute(
            select(
                Referral.status,
                func.count(),
                func.coalesce(func.sum(Referral.order_net_minor), 0),
                func.coalesce(
                    func.sum(Referral.inviter_reward_minor + Referral.friend_reward_minor), 0
                ),
            )
            .join(ReferralCode, and_(ReferralCode.id == Referral.code_id))
            .where(ReferralCode.programme_id == programme_id)
            .group_by(Referral.status)
        )
    ).all()
    statuses = {str(s): int(n) for s, n, _, _ in rows}
    counted = [r for r in rows if r[0] in ("pending", "confirmed")]
    return Totals(
        orders=sum(int(r[1]) for r in counted),
        revenue_minor=sum(int(r[2]) for r in counted),
        reward_cost_minor=sum(int(r[3]) for r in counted),
        statuses=statuses,
    )
