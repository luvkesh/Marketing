"""Customer groups (backlog H.1.2, ``mos.customers.groups``): snapshots of the brand's
customers by how recently, how often and how much they buy. Making a snapshot needs
``audience.write``; reading needs ``analytics.read``. Customers are shown by their
reference (a keyed hash) only."""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.customers import groups as service
from mos.customers import rfm
from mos.customers.models import CustomerGroupMember, CustomerGroupSnapshot
from mos.measurement.values import MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["customer groups"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("audience.write"))]
GroupKey = Literal[
    "champions",
    "loyal",
    "new",
    "promising",
    "cant_lose",
    "at_risk",
    "hibernating",
    "need_attention",
]


class CustomerGroupOut(BaseModel):
    key: GroupKey
    label: str = Field(description="The group's name in plain words.")
    meaning: str
    rule: dict[str, tuple[int, int]] = Field(description="Score ranges: r, f and m, 1 to 5.")
    customers: MetricValue
    orders: MetricValue
    value: MetricValue = Field(description="Orders' value after refunds, in minor units.")


class CustomerGroupSnapshotOut(BaseModel):
    id: UUID
    as_of: date
    window_days: int
    currency: str
    data_realm: str
    rule_version: str
    status: Literal["ready", "unavailable"]
    reason: str | None
    customers: int
    orders: int
    left_out_orders: int
    left_out: dict[str, int] = Field(
        description="Orders not counted, by reason: no_customer, other_currency, refunded."
    )
    groups: list[CustomerGroupOut] = Field(description="Empty when the snapshot is unavailable.")
    created_by: UUID | None
    created_at: datetime


class CustomerGroupMemberOut(BaseModel):
    customer_ref: str = Field(description="The customer's keyed reference, never an address.")
    group: GroupKey
    recency_days: int
    frequency: int
    value_minor: int
    r_score: int
    f_score: int
    m_score: int


class CustomerGroupMembersOut(BaseModel):
    total: int
    members: list[CustomerGroupMemberOut]


def _value(row: CustomerGroupSnapshot, kpi: str, value: int, unit: str) -> MetricValue:
    return MetricValue(
        kpi=kpi,
        version=1,
        status="ok",
        value=str(value),
        unit=unit,
        currency=row.currency if unit == "minor_units" else None,
        classification="calculated",
        rows=row.orders,
        period=(row.as_of - timedelta(days=row.window_days - 1), row.as_of),
        data_realm=row.data_realm,
        context={"rule_version": row.rule_version, "snapshot_id": str(row.id)},
    )


def snapshot_out(row: CustomerGroupSnapshot) -> CustomerGroupSnapshotOut:
    groups: list[CustomerGroupOut] = []
    if row.status == "ready":
        for rule in rfm.GROUPS:
            g = row.groups[rule.group]
            groups.append(
                CustomerGroupOut(
                    key=rule.group,
                    label=rule.label,
                    meaning=rule.meaning,
                    rule={"r": rule.r, "f": rule.f, "m": rule.m},
                    customers=_value(row, "customer_group.customers", g["customers"], "count"),
                    orders=_value(row, "customer_group.orders", g["orders"], "count"),
                    value=_value(row, "customer_group.value", g["value_minor"], "minor_units"),
                )
            )
    return CustomerGroupSnapshotOut(
        id=row.id,
        as_of=row.as_of,
        window_days=row.window_days,
        currency=row.currency,
        data_realm=row.data_realm,
        rule_version=row.rule_version,
        status=row.status,
        reason=row.reason,
        customers=row.customers,
        orders=row.orders,
        left_out_orders=row.left_out_orders,
        left_out=dict(row.left_out),
        groups=groups,
        created_by=row.created_by,
        created_at=row.created_at,
    )


def member_out(row: CustomerGroupMember) -> CustomerGroupMemberOut:
    return CustomerGroupMemberOut(
        customer_ref=row.customer_ref,
        group=row.group_key,
        recency_days=row.recency_days,
        frequency=row.frequency,
        value_minor=row.value_minor,
        r_score=row.r_score,
        f_score=row.f_score,
        m_score=row.m_score,
    )


@router.post("/customer-groups/snapshots", response_model=CustomerGroupSnapshotOut, status_code=201)
async def make_snapshot(
    body: service.SnapshotIn, s: Write, maker: Maker
) -> CustomerGroupSnapshotOut:
    """Sort the brand's customers into groups from the orders in the window. With no
    orders, or too few customers, the snapshot is ``unavailable`` with the reason. 422
    ``invalid_timezone`` when the brand's time zone is not known."""
    async with tenant_session(s.ctx, maker) as session:
        return snapshot_out(await service.make(session, s.ctx, s.brand_id, body))


@router.get("/customer-groups/snapshots", response_model=list[CustomerGroupSnapshotOut])
async def list_snapshots(
    s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[CustomerGroupSnapshotOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        return [snapshot_out(r) for r in await service.listed(session, s.brand_id, limit)]


@router.get("/customer-groups/snapshots/{snapshot_id}", response_model=CustomerGroupSnapshotOut)
async def get_snapshot(snapshot_id: UUID, s: Read, maker: Maker) -> CustomerGroupSnapshotOut:
    async with tenant_session(s.ctx, maker) as session:
        return snapshot_out(await service.get(session, s.brand_id, snapshot_id))


@router.get(
    "/customer-groups/snapshots/{snapshot_id}/members", response_model=CustomerGroupMembersOut
)
async def list_members(
    snapshot_id: UUID,
    s: Read,
    maker: Maker,
    group: Annotated[GroupKey | None, Query(description="Only this group.")] = None,
    limit: Annotated[int, Query(ge=1, le=service.MAX_MEMBERS_PAGE)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CustomerGroupMembersOut:
    """Highest value first."""
    async with tenant_session(s.ctx, maker) as session:
        total, rows = await service.members(session, s.brand_id, snapshot_id, group, limit, offset)
        return CustomerGroupMembersOut(total=total, members=[member_out(r) for r in rows])
