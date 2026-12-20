"""An organization's plan and what it uses of each limit (backlog 9.2.2). Any member may
read it (``org.read``); plans are assigned by the platform operator (``/admin/v1``)."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mos.api.deps import Maker, require
from mos.billing import plans as plan_usage
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.model_gateway import quota
from mos.plans import credits, features
from mos.plans.models import CreditEntry

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["plan"])
Read = Annotated[OrgContext, Depends(require("org.read"))]


class LimitOut(BaseModel):
    limit: Literal["seats", "brands", "ai_spend_month_minor", "posts_month"]
    used: int = Field(
        description="seats: active members and open invitations; brands: active brands; "
        "ai_spend_month_minor: model and media spend this UTC month in minor units, rounded "
        "up; posts_month: live posts going out by API this UTC month."
    )
    allowed: int | None = Field(description="None: the plan sets no limit.")
    reached: bool


class MissingFeatureOut(BaseModel):
    feature: str = Field(description="campaigns, ads, insights, team_tools or autopilot.")
    name: str = Field(description="What it is, in plain words.")
    included_in: list[str] = Field(description="Names of the plans that include it.")


class PlanOut(BaseModel):
    key: str
    name: str
    since: datetime | None = Field(description="When it was assigned (None: the default plan).")
    ai_currency: str
    month_starts_at: datetime
    month_resets_at: datetime
    limits: list[LimitOut]
    missing_features: list[MissingFeatureOut] = Field(
        description="What the plan leaves out (empty for a plan outside the price list)."
    )


def missing_features(plan_key: str) -> list[MissingFeatureOut]:
    """What the plan leaves out: read from the price list, in code."""
    priced = credits.priced(plan_key)
    if priced is None:
        return []
    return [
        MissingFeatureOut(
            feature=gate,
            name=name,
            included_in=features.refusal(priced, gate).detail["included_in"],
        )
        for gate, name in features.NAMES.items()
        if not features.has(priced, gate)
    ]


@router.get("/plan", response_model=PlanOut)
async def get_plan(ctx: Read, maker: Maker, request: Request) -> PlanOut:
    settings: Settings = request.app.state.settings
    defaults = quota.QuotaDefaults(
        settings.model_daily_quota_minor, settings.model_monthly_quota_minor
    )
    async with tenant_session(ctx, maker) as session:
        s = await plan_usage.status(session, ctx, defaults)
    return PlanOut(
        missing_features=missing_features(s.plan.key),
        key=s.plan.key,
        name=s.plan.name,
        since=s.since,
        ai_currency=s.ai_currency,
        month_starts_at=s.month_starts_at,
        month_resets_at=s.month_resets_at,
        limits=[
            LimitOut(
                limit=u.limit,
                used=u.used,
                allowed=u.allowed,
                reached=u.allowed is not None and u.used >= u.allowed,
            )
            for u in s.limits
        ],
    )


class GrantOut(BaseModel):
    source: Literal["plan", "pack", "trial", "adjustment"]
    credits: int
    left: int
    expires_at: datetime | None = Field(description="None: these credits do not end.")


class CreditEntryOut(BaseModel):
    kind: Literal["grant", "spend"]
    credits: int
    source: str | None
    action: str | None
    created_at: datetime


class CreditsOut(BaseModel):
    metered: bool = Field(
        description="False: the organization's plan is not from the price list, so it has "
        "no credits and nothing is counted."
    )
    plan: str | None = Field(description="The price list's plan (starter, growth, ...).")
    balance: int = Field(description="Credits left over all grants that have not ended.")
    grants: list[GrantOut] = Field(description="Soonest to end first; spent in this order.")
    prices: dict[str, int] = Field(description="Credits one action costs, by action.")
    price_list_version: int
    recent: list[CreditEntryOut]


def _entry(e: CreditEntry) -> CreditEntryOut:
    return CreditEntryOut.model_validate(e, from_attributes=True)


@router.get("/credits", response_model=CreditsOut)
async def get_credits(ctx: Read, maker: Maker) -> CreditsOut:
    """The organization's credits: the balance, each grant with what is left of it, the
    price of each action and the latest entries. For a metered organization the month's plan
    credits are granted on the first read or spend of the month."""
    async with tenant_session(ctx, maker) as session:
        s = await credits.status(session, ctx)
        latest = await credits.recent(session, ctx.org_id) if s.plan is not None else []
        return CreditsOut(
            metered=s.plan is not None,
            plan=s.plan.key if s.plan is not None else None,
            balance=s.balance,
            grants=[
                GrantOut(
                    source=g.grant.source,
                    credits=g.grant.credits,
                    left=g.left,
                    expires_at=g.grant.expires_at,
                )
                for g in s.grants
            ],
            prices=dict(s.prices.actions),
            price_list_version=s.prices.version,
            recent=[_entry(e) for e in latest],
        )
