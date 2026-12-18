"""Referral programmes (backlog H.2.1, H.2.2, ``mos.customers.referrals``): the terms, each
customer's code and the referred orders with what they earned. Programmes need
``audience.write``; issuing a code takes a customer's address, so it needs
``contacts.manage``; reading needs ``analytics.read``. Rewards are recorded, never paid by
software."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.customers import referrals as service
from mos.customers.models import Referral, ReferralCode, ReferralProgramme
from mos.measurement.values import MetricValue
from mos.vault.secrets import Keyring

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["referrals"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("audience.write"))]
IssueCodes = Annotated[BrandScope, Depends(brand_scope("contacts.manage"))]
ReferralStatus = Literal["pending", "confirmed", "cancelled", "refused"]


class RewardOut(BaseModel):
    kind: Literal["fixed", "percent"]
    value: int = Field(description="fixed: minor units; percent: basis points.")
    cap_minor: int | None


class ProgrammeOut(BaseModel):
    id: UUID
    name: str
    status: Literal["draft", "active", "ended"]
    starts_on: date
    ends_on: date | None
    currency: str
    inviter_reward: RewardOut
    friend_reward: RewardOut
    min_order_minor: int
    first_order_only: bool
    hold_days: int
    version: int
    created_by: UUID | None
    created_at: datetime


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "ended"]


class CodeOut(BaseModel):
    id: UUID
    programme_id: UUID
    code: str
    customer_ref: str = Field(description="The inviter's keyed reference, never an address.")
    status: Literal["active", "revoked"]
    created_at: datetime


class IssuedOut(BaseModel):
    code: CodeOut
    created: bool = Field(description="False when the customer already had this code.")


class ReferralOut(BaseModel):
    id: UUID
    order_id: UUID
    code: str
    code_id: UUID | None
    status: ReferralStatus
    reason: str | None = Field(
        description="Why it earned nothing: unknown_code, code_revoked, outside_programme,"
        " other_currency, no_customer, self_referral, not_first_order, already_referred,"
        " below_minimum, refunded."
    )
    ordered_at: datetime
    currency: str
    order_net_minor: int
    inviter_reward_minor: int
    friend_reward_minor: int
    confirm_after: datetime | None
    settled_at: datetime | None


class MatchedOut(BaseModel):
    matched: int
    refused: int
    confirmed: int
    cancelled: int


class ProgrammeResultsOut(BaseModel):
    referred_orders: MetricValue
    revenue: MetricValue = Field(description="Referred orders' value after refunds.")
    reward_cost: MetricValue = Field(description="Rewards earned by inviters and friends.")
    cost_per_referred_order: MetricValue
    statuses: dict[str, int]


def _reward(kind: str, value: int, cap: int | None) -> RewardOut:
    return RewardOut(kind=kind, value=value, cap_minor=cap)


def programme_out(row: ReferralProgramme) -> ProgrammeOut:
    return ProgrammeOut(
        id=row.id,
        name=row.name,
        status=row.status,
        starts_on=row.starts_on,
        ends_on=row.ends_on,
        currency=row.currency,
        inviter_reward=_reward(
            row.inviter_reward_kind, row.inviter_reward_value, row.inviter_reward_cap_minor
        ),
        friend_reward=_reward(
            row.friend_reward_kind, row.friend_reward_value, row.friend_reward_cap_minor
        ),
        min_order_minor=row.min_order_minor,
        first_order_only=row.first_order_only,
        hold_days=row.hold_days,
        version=row.version,
        created_by=row.created_by,
        created_at=row.created_at,
    )


def code_out(row: ReferralCode) -> CodeOut:
    return CodeOut(
        id=row.id,
        programme_id=row.programme_id,
        code=row.code,
        customer_ref=row.customer_ref,
        status=row.status,
        created_at=row.created_at,
    )


def referral_out(row: Referral) -> ReferralOut:
    return ReferralOut(
        id=row.id,
        order_id=row.order_id,
        code=row.code,
        code_id=row.code_id,
        status=row.status,
        reason=row.reason,
        ordered_at=row.ordered_at,
        currency=row.currency,
        order_net_minor=row.order_net_minor,
        inviter_reward_minor=row.inviter_reward_minor,
        friend_reward_minor=row.friend_reward_minor,
        confirm_after=row.confirm_after,
        settled_at=row.settled_at,
    )


@router.post("/referral-programmes", response_model=ProgrammeOut, status_code=201)
async def create_programme(body: service.ProgrammeIn, s: Write, maker: Maker) -> ProgrammeOut:
    """Draft a programme. 409 ``name_taken``."""
    async with tenant_session(s.ctx, maker) as session:
        return programme_out(await service.create(session, s.ctx, s.brand_id, body))


@router.get("/referral-programmes", response_model=list[ProgrammeOut])
async def list_programmes(s: Read, maker: Maker) -> list[ProgrammeOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        return [programme_out(r) for r in await service.listed(session, s.brand_id)]


@router.get("/referral-programmes/{programme_id}", response_model=ProgrammeOut)
async def get_programme(programme_id: UUID, s: Read, maker: Maker) -> ProgrammeOut:
    async with tenant_session(s.ctx, maker) as session:
        return programme_out(await service.get(session, s.brand_id, programme_id))


@router.put("/referral-programmes/{programme_id}", response_model=ProgrammeOut)
async def update_programme(
    programme_id: UUID, body: service.ProgrammeIn, s: Write, maker: Maker
) -> ProgrammeOut:
    """Replace a draft's terms. 409 ``programme_not_draft`` once active."""
    async with tenant_session(s.ctx, maker) as session:
        return programme_out(await service.update(session, s.ctx, s.brand_id, programme_id, body))


@router.post("/referral-programmes/{programme_id}/status", response_model=ProgrammeOut)
async def set_programme_status(
    programme_id: UUID, body: StatusIn, s: Write, maker: Maker
) -> ProgrammeOut:
    """draft → active → ended. 409 ``invalid_transition``."""
    async with tenant_session(s.ctx, maker) as session:
        return programme_out(
            await service.set_status(session, s.ctx, s.brand_id, programme_id, body.status)
        )


@router.post("/referral-programmes/{programme_id}/codes", response_model=IssuedOut, status_code=201)
async def issue_code(
    programme_id: UUID,
    body: service.CustomerBody,
    s: IssueCodes,
    request: Request,
    response: Response,
    maker: Maker,
) -> IssuedOut:
    """The customer's code, made the first time (201) or as before (200). The address is
    used for the customer's reference only and not kept. 422 ``customer_required``,
    ``invalid_customer``; 409 ``programme_ended``."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        row, created = await service.issue_code(
            session, s.ctx, keyring, s.brand_id, programme_id, body
        )
        out = IssuedOut(code=code_out(row), created=created)
    if not created:
        response.status_code = 200
    return out


@router.get("/referral-programmes/{programme_id}/codes", response_model=list[CodeOut])
async def list_codes(
    programme_id: UUID,
    s: Read,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[CodeOut]:
    """Oldest first."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            code_out(r)
            for r in await service.codes(session, s.brand_id, programme_id, limit, offset)
        ]


@router.get("/referral-programmes/{programme_id}/results", response_model=ProgrammeResultsOut)
async def programme_results(programme_id: UUID, s: Read, maker: Maker) -> ProgrammeResultsOut:
    """Pending and confirmed referrals; cost per referred order is unavailable with none."""
    async with tenant_session(s.ctx, maker) as session:
        programme = await service.get(session, s.brand_id, programme_id)
        t = await service.totals(session, s.brand_id, programme_id)

    def value(kpi: str, amount: int | None, unit: str, reason: str | None = None) -> MetricValue:
        return MetricValue(
            kpi=kpi,
            version=1,
            status="ok" if amount is not None else "unavailable",
            value=None if amount is None else str(amount),
            unit=unit,
            currency=programme.currency if unit == "minor_units" else None,
            classification="calculated" if amount is not None else "unavailable",
            reason=reason,
            rows=t.orders,
            context={"programme_id": str(programme_id)},
        )

    per = None if t.orders == 0 else t.reward_cost_minor // t.orders
    return ProgrammeResultsOut(
        referred_orders=value("referral.orders", t.orders, "count"),
        revenue=value("referral.revenue", t.revenue_minor, "minor_units"),
        reward_cost=value("referral.reward_cost", t.reward_cost_minor, "minor_units"),
        cost_per_referred_order=value(
            "referral.cost_per_order",
            per,
            "minor_units",
            None if per is not None else "no referred orders yet",
        ),
        statuses=t.statuses,
    )


@router.get("/referrals", response_model=list[ReferralOut])
async def list_referrals(
    s: Read,
    maker: Maker,
    programme_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[ReferralStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ReferralOut]:
    """Newest order first."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            referral_out(r)
            for r in await service.referrals(
                session, s.brand_id, programme_id, status, limit, offset
            )
        ]


@router.post("/referrals/match", response_model=MatchedOut)
async def match_referrals(s: Write, maker: Maker) -> MatchedOut:
    """Match orders with codes and settle pending rewards now (it also runs after every
    orders batch)."""
    async with tenant_session(s.ctx, maker) as session:
        m = await service.match(session, s.ctx, s.brand_id)
    return MatchedOut(
        matched=m.matched, refused=m.refused, confirmed=m.confirmed, cancelled=m.cancelled
    )
