"""Loyalty points (backlog H.2.3, ``mos.customers.loyalty``): the brand's programme, its
customers' balances and tiers, and redemptions or corrections a person records. Terms need
``audience.write``; an adjustment names a customer by address, so it needs
``contacts.manage``; reading needs ``analytics.read``. Points are spent in the brand's own
systems: nothing is paid by software."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.customers import loyalty as service
from mos.customers.models import LoyaltyProgramme
from mos.customers.referrals import CustomerBody
from mos.measurement.values import MetricValue
from mos.vault.secrets import Keyring

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["loyalty"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("audience.write"))]
Adjust = Annotated[BrandScope, Depends(brand_scope("contacts.manage"))]


class TierOut(BaseModel):
    name: str
    min_points: int


class LoyaltyProgrammeOut(BaseModel):
    id: UUID
    name: str
    status: Literal["draft", "active", "paused"]
    starts_on: date
    currency: str
    unit_minor: int
    points_per_unit: int
    tiers: list[TierOut]
    expiry_days: int | None
    version: int
    created_at: datetime
    updated_at: datetime


class LoyaltyStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "paused"]


class AdjustmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer: CustomerBody
    points: int = Field(
        ge=-service.MAX_POINTS,
        le=service.MAX_POINTS,
        description="Negative for a redemption.",
    )
    note: str = Field(min_length=3, max_length=500)


class BalanceOut(BaseModel):
    customer_ref: str = Field(description="The customer's keyed reference, never an address.")
    points: int
    tier: str | None


class LoyaltySummaryOut(BaseModel):
    members: MetricValue = Field(description="Customers with points.")
    points_outstanding: MetricValue
    by_tier: dict[str, int]


def programme_out(row: LoyaltyProgramme) -> LoyaltyProgrammeOut:
    return LoyaltyProgrammeOut(
        id=row.id,
        name=row.name,
        status=row.status,
        starts_on=row.starts_on,
        currency=row.currency,
        unit_minor=row.unit_minor,
        points_per_unit=row.points_per_unit,
        tiers=[TierOut.model_validate(t) for t in row.tiers],
        expiry_days=row.expiry_days,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.put("/loyalty-programme", response_model=LoyaltyProgrammeOut)
async def save_programme(
    body: service.TermsIn, s: Write, maker: Maker, response: Response
) -> LoyaltyProgrammeOut:
    """Create (201, as a draft) or change the brand's programme; changes apply to orders
    earned after them."""
    async with tenant_session(s.ctx, maker) as session:
        row, created = await service.save(session, s.ctx, s.brand_id, body)
        out = programme_out(row)
    if created:
        response.status_code = 201
    return out


@router.get("/loyalty-programme", response_model=LoyaltyProgrammeOut)
async def get_programme(s: Read, maker: Maker) -> LoyaltyProgrammeOut:
    async with tenant_session(s.ctx, maker) as session:
        return programme_out(await service.required(session, s.brand_id))


@router.post("/loyalty-programme/status", response_model=LoyaltyProgrammeOut)
async def set_programme_status(
    body: LoyaltyStatusIn, s: Write, maker: Maker
) -> LoyaltyProgrammeOut:
    """Active: orders earn points from the next batch on. Paused: nothing accrues."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.set_status(session, s.ctx, s.brand_id, body.status)
        if row.status == "active":
            await service.accrue(session, s.ctx, s.brand_id)
        return programme_out(row)


@router.get("/loyalty-programme/balances", response_model=list[BalanceOut])
async def list_balances(
    s: Read,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[BalanceOut]:
    """Customers with points, most first."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            BalanceOut(customer_ref=b.customer_ref, points=b.points, tier=b.tier)
            for b in await service.balances(session, s.brand_id, limit, offset)
        ]


@router.post("/loyalty-programme/adjustments", response_model=BalanceOut, status_code=201)
async def adjust_points(
    body: AdjustmentIn, s: Adjust, request: Request, maker: Maker
) -> BalanceOut:
    """Record a redemption or a correction with a note. 409 ``not_enough_points``; 422
    ``customer_required``, ``invalid_customer``."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        ref, balance = await service.adjust(
            session, s.ctx, keyring, s.brand_id, body.customer, body.points, body.note
        )
        row = await service.required(session, s.brand_id)
        return BalanceOut(
            customer_ref=ref, points=balance, tier=service.tier_of(row.tiers, balance)
        )


@router.get("/loyalty-programme/summary", response_model=LoyaltySummaryOut)
async def programme_summary(s: Read, maker: Maker) -> LoyaltySummaryOut:
    async with tenant_session(s.ctx, maker) as session:
        t = await service.summary(session, s.brand_id)

    def value(kpi: str, amount: int) -> MetricValue:
        return MetricValue(
            kpi=kpi,
            version=1,
            status="ok",
            value=str(amount),
            unit="count" if kpi.endswith("members") else "points",
            classification="calculated",
            rows=t.members,
        )

    return LoyaltySummaryOut(
        members=value("loyalty.members", t.members),
        points_outstanding=value("loyalty.points_outstanding", t.points_outstanding),
        by_tier=t.by_tier,
    )
