"""Daily spend checks (backlog 7.5.1): per ad account and day, what the platform reported
against what the product's reservations allowed, the alert raised once a day passes the
organization's threshold, and the thresholds themselves."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.ads import spend_checks
from mos.ads.models import MAX_BUDGET_MINOR, MAX_THRESHOLD_PERCENT, SpendCheck
from mos.api.deps import BrandScope, Maker, brand_scope, require
from mos.core.db import OrgContext, tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["ads"])

Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("ads.manage"))]
OrgRead = Annotated[OrgContext, Depends(require("org.read"))]
Govern = Annotated[OrgContext, Depends(require("governance.manage"))]
Currency = Annotated[str, Path(pattern=r"^[A-Z]{3}$")]


class CampaignDayOut(BaseModel):
    campaign_ref: str = Field(description="The platform's campaign id.")
    reported_minor: int
    allowed_minor: int | None = Field(
        description="The most its reservations allowed that day; None when one of them no "
        "longer says which days it covers."
    )
    over_minor: int
    reserved: bool = Field(description="False: the product never reserved for it.")
    kind: Literal["estimated", "confirmed"]


class ThresholdOut(BaseModel):
    amount_minor: int
    percent: int


class SpendCheckOut(BaseModel):
    id: UUID
    brand_id: UUID
    integration_account_id: UUID
    channel: str
    day: date = Field(description="A day of the ad account's time zone.")
    currency: str
    reported_minor: int
    allowed_minor: int
    over_minor: int = Field(description="What campaigns spent past what they were allowed.")
    kind: Literal["estimated", "confirmed"] = Field(
        description="Confirmed once the platform stops revising every campaign's day."
    )
    campaigns: list[CampaignDayOut]
    threshold: ThresholdOut = Field(description="What the day was last compared with.")
    data_realm: str
    checked_at: datetime
    alerted_at: datetime | None = Field(description="When it first passed the threshold.")
    acknowledged_at: datetime | None
    acknowledged_by: UUID | None
    acknowledgement: str | None


class AcknowledgeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=3, max_length=500, description="What you found or did.")


class ThresholdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_minor: int = Field(ge=0, le=MAX_BUDGET_MINOR)
    percent: int = Field(ge=0, le=MAX_THRESHOLD_PERCENT)


class CurrencyThresholdOut(BaseModel):
    currency: str
    amount_minor: int
    percent: int
    updated_at: datetime
    updated_by: UUID


class ThresholdsOut(BaseModel):
    thresholds: list[CurrencyThresholdOut]
    default: str = Field(
        description="What a currency without one uses: one unit of it and 1 percent."
    )


def _out(c: SpendCheck) -> SpendCheckOut:
    return SpendCheckOut.model_validate(
        {
            "id": c.id,
            "brand_id": c.brand_id,
            "integration_account_id": c.integration_account_id,
            "channel": c.channel,
            "day": c.day,
            "currency": c.currency,
            "reported_minor": c.reported_minor,
            "allowed_minor": c.allowed_minor,
            "over_minor": c.over_minor,
            "kind": c.kind,
            "campaigns": c.campaigns,
            "threshold": c.threshold,
            "data_realm": c.data_realm,
            "checked_at": c.checked_at,
            "alerted_at": c.alerted_at,
            "acknowledged_at": c.acknowledged_at,
            "acknowledged_by": c.acknowledged_by,
            "acknowledgement": c.acknowledgement,
        }
    )


@router.get("/brands/{brand_id}/spend-checks", response_model=list[SpendCheckOut])
async def list_spend_checks(
    s: Read,
    maker: Maker,
    integration_account_id: Annotated[UUID | None, Query()] = None,
    alerts: Annotated[Literal["open", "all"] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=400)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[SpendCheckOut]:
    """Newest day first; ``alerts=open`` keeps the days whose alert nobody acknowledged,
    ``alerts=all`` every day that alerted."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await spend_checks.listed(
            session,
            s.brand_id,
            integration_account_id=integration_account_id,
            open_alerts=alerts == "open",
            limit=limit,
            offset=offset,
        )
        if alerts == "all":
            rows = [r for r in rows if r.alerted_at is not None]
        return [_out(r) for r in rows]


@router.post("/brands/{brand_id}/spend-checks/{check_id}/acknowledge", response_model=SpendCheckOut)
async def acknowledge_spend_check(
    check_id: UUID, body: AcknowledgeIn, s: Manage, maker: Maker
) -> SpendCheckOut:
    """Say you looked at a day's alert, and what you found or did. 403 ``people_only``;
    409 ``not_alerted``, ``already_acknowledged``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await spend_checks.acknowledge(session, s.ctx, s.brand_id, check_id, body.note)
        return _out(row)


@router.get("/spend-alert-thresholds", response_model=ThresholdsOut)
async def list_spend_alert_thresholds(ctx: OrgRead, maker: Maker) -> ThresholdsOut:
    async with tenant_session(ctx, maker) as session:
        rows = await spend_checks.thresholds(session)
        return ThresholdsOut(
            thresholds=[
                CurrencyThresholdOut(
                    currency=r.currency,
                    amount_minor=r.amount_minor,
                    percent=r.percent,
                    updated_at=r.updated_at,
                    updated_by=r.updated_by,
                )
                for r in rows
            ],
            default="One unit of the currency and 1 percent of what was allowed.",
        )


@router.put("/spend-alert-thresholds/{currency}", response_model=CurrencyThresholdOut)
async def set_spend_alert_threshold(
    currency: Currency, body: ThresholdIn, ctx: Govern, maker: Maker
) -> CurrencyThresholdOut:
    """How far past what it was allowed an ad account's day in this currency may spend
    before it alerts: both the amount (minor units) and the percent must be passed."""
    async with tenant_session(ctx, maker) as session:
        r = await spend_checks.set_threshold(
            session, ctx, currency, body.amount_minor, body.percent
        )
        return CurrencyThresholdOut(
            currency=r.currency,
            amount_minor=r.amount_minor,
            percent=r.percent,
            updated_at=r.updated_at,
            updated_by=r.updated_by,
        )
