"""An organization's plan and what it uses of each limit (backlog 9.2.2). Any member may
read it (``org.read``); plans are assigned by the platform operator (``/admin/v1``)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from mos.api.deps import Maker, require
from mos.billing import plans as plan_usage
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.model_gateway import quota
from mos.plans import credits, features, requests
from mos.plans.models import PlanRequest
from mos.tenancy import service as tenancy

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["plan"])
Read = Annotated[OrgContext, Depends(require("org.read"))]
Manage = Annotated[OrgContext, Depends(require("org.update"))]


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
    left: int = Field(
        description="What is left of it, with what refunds gave back to it (a refund is not "
        "a grant of its own here)."
    )
    expires_at: datetime | None = Field(description="None: these credits do not end.")
    refund: bool = Field(
        default=False,
        description="Credits given back for failed work whose own grant is not listed.",
    )


class CreditEntryOut(BaseModel):
    kind: Literal["grant", "spend"]
    credits: int = Field(
        description="A spend is the whole charge, however many grants paid it; a refund is "
        "all it gave back for one charge."
    )
    source: str | None
    action: str | None = Field(
        description="What the spend paid for, or what a refund gives back for."
    )
    created_at: datetime
    refund: bool = Field(
        default=False, description="Credits given back for work that failed, not a new grant."
    )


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


def _entry(e: credits.Activity) -> CreditEntryOut:
    return CreditEntryOut.model_validate(e, from_attributes=True)


@router.get("/credits", response_model=CreditsOut)
async def get_credits(ctx: Read, maker: Maker) -> CreditsOut:
    """The organization's credits: the balance, each grant with what is left of it, the
    price of each action and the latest entries (one per charge, grant or refund). For a
    metered organization the month's plan credits are granted on the first read or spend of
    the month."""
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
                    refund=credits.is_refund(g.grant),
                )
                for g in credits.by_source(s.grants)
            ],
            prices=dict(s.prices.actions),
            price_list_version=s.prices.version,
            recent=[_entry(e) for e in latest],
        )


# --- asking for another plan (until paying online is built, backlog 9.2.3) ---------------


class PlanChoiceOut(BaseModel):
    key: str = Field(description="The price list's plan key (payg, starter, growth, scale).")
    name: str
    price_month_minor: int = Field(description="Before GST, in minor units of `currency`.")
    price_month_with_gst_minor: int
    price_year_minor: int = Field(
        description="Paying yearly, before GST (`yearly_months_charged` months for twelve)."
    )
    price_year_with_gst_minor: int = 0
    credits_month: int
    seats: int
    brands: int
    posts_month: int
    autopilot: bool = Field(description="False: work runs only when asked, never on a schedule.")
    features: list[str] = Field(description="What it adds: campaigns, ads, insights, team_tools.")
    current: bool = Field(description="The organization is on this plan now.")


class PlanRequestOut(BaseModel):
    id: UUID
    plan: str
    billing: Literal["monthly", "yearly"]
    note: str | None
    status: Literal["open", "done", "withdrawn"]
    requested_by: UUID
    created_at: datetime


class PlanDeclinedOut(BaseModel):
    plan: str = Field(description="The price list's plan key that was asked for.")
    reason: str = Field(description="Why the platform team declined it, as they wrote it.")
    declined_at: datetime


class PlanChoicesOut(BaseModel):
    currency: str
    gst_basis_points: int
    yearly_months_charged: int
    price_list_version: int
    plans: list[PlanChoiceOut]
    request: PlanRequestOut | None = Field(description="The open ask for another plan, if any.")
    declined: PlanDeclinedOut | None = Field(
        default=None,
        description="The last ask, when the platform team declined it and no newer ask is open.",
    )
    pay_online: bool = Field(
        description="False: paying online is not built yet; an ask goes to the provider, who "
        "sets the plan up."
    )


class PlanRequestIn(BaseModel):
    plan: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    billing: Literal["monthly", "yearly"] = "monthly"
    note: str | None = Field(default=None, max_length=500)


def request_out(r: PlanRequest) -> PlanRequestOut:
    return PlanRequestOut.model_validate(r, from_attributes=True)


@router.get("/plan/choices", response_model=PlanChoicesOut)
async def plan_choices(ctx: Read, maker: Maker) -> PlanChoicesOut:
    """The plans the organization can move to, from the newest price list, with the one it
    is on marked, and its open ask for another plan."""
    async with tenant_session(ctx, maker) as session:
        prices, found = await requests.choices(session, ctx.org_id)
        asked = await requests.open_request(session, ctx.org_id)
        declined = await requests.last_declined(session, ctx.org_id) if asked is None else None
        return PlanChoicesOut(
            currency=prices.currency,
            gst_basis_points=prices.gst_basis_points,
            yearly_months_charged=prices.yearly_months_charged,
            price_list_version=prices.version,
            plans=[
                PlanChoiceOut(
                    key=c.plan.key,
                    name=c.plan.name,
                    price_month_minor=c.plan.price_month_minor,
                    price_month_with_gst_minor=prices.with_gst(c.plan.price_month_minor),
                    price_year_minor=prices.yearly_minor(c.plan),
                    price_year_with_gst_minor=prices.with_gst(prices.yearly_minor(c.plan)),
                    credits_month=c.plan.credits_month,
                    seats=c.plan.seats,
                    brands=c.plan.brands,
                    posts_month=c.plan.posts_month,
                    autopilot=c.plan.autopilot,
                    features=list(c.plan.features),
                    current=c.current,
                )
                for c in found
            ],
            request=request_out(asked) if asked is not None else None,
            declined=(
                PlanDeclinedOut(plan=declined.plan, reason=declined.reason, declined_at=declined.at)
                if declined is not None
                else None
            ),
            pay_online=False,
        )


@router.put("/plan/request", response_model=PlanRequestOut)
async def ask_for_plan(body: PlanRequestIn, ctx: Manage, maker: Maker) -> PlanRequestOut:
    """Ask the provider to move the organization to a plan from the price list (``org.update``:
    the Super Admin and admins, on every brand: 403 ``all_brands_required`` for someone
    limited to some brands). Asking again changes the open ask. 404 for a plan not in the
    price list; 409 ``already_on_plan``. Nothing changes until the operator sets the plan."""
    tenancy.whole_organization(ctx)
    async with tenant_session(ctx, maker) as session:
        row = await requests.ask(session, ctx, plan=body.plan, billing=body.billing, note=body.note)
        return request_out(row)


@router.delete("/plan/request", status_code=204)
async def withdraw_plan_request(ctx: Manage, maker: Maker) -> Response:
    """Take back the open ask (404 when there is none). Only for people on every brand."""
    tenancy.whole_organization(ctx)
    async with tenant_session(ctx, maker) as session:
        await requests.withdraw(session, ctx)
    return Response(status_code=204)
