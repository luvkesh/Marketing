"""Budgets (backlog 7.1.1): the organization's spending limits, set by people only.

Making a budget, raising its limit, making it soft, taking its protection off or retiring
it needs ``budget.manage`` (owners) and a sign-in with a second factor in the last few
minutes; lowering a limit, making a budget hard or protected, or renaming it needs
``governance.manage``. Every member can read the budgets of the brands they work on.
"""

from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import Maker, RecentSignIn, require
from mos.budget import pacing, service, usage
from mos.budget.models import MAX_LIMIT_MINOR, PERIODS, Budget, BudgetRevision
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import forbidden
from mos.core.money import CurrencyCode
from mos.governance.models import ActionRequest

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["budgets"])
OrgRead = Annotated[OrgContext, Depends(require("org.read"))]
Govern = Annotated[OrgContext, Depends(require("governance.manage"))]
Owner = Annotated[OrgContext, Depends(require("budget.manage"))]

Period = Literal[PERIODS]  # type: ignore[valid-type]
Limit = Annotated[int, Field(gt=0, le=MAX_LIMIT_MINOR, description="Minor units (paise).")]
Name = Annotated[str, Field(min_length=1, max_length=120)]
Note = Annotated[str | None, Field(default=None, max_length=500)]


class BudgetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    brand_id: UUID | None = Field(default=None, description="None: the whole organization.")
    channel: str | None = Field(default=None, min_length=1, max_length=40, pattern=r"^[a-z0-9_]+$")
    campaign_id: UUID | None = Field(default=None, description="A planning campaign.")
    period: Period = Field(
        description="A limit for each calendar day, week (from Monday), month, quarter or "
        "year in the budget's time zone, or one limit in total from the first day to the last."
    )
    starts_on: date
    ends_on: date | None = Field(default=None, description="Included. Needed for total.")
    time_zone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    limit_minor: Limit
    currency: CurrencyCode
    hard: bool = Field(default=True, description="Nothing reserves past a hard limit.")
    protected: bool = Field(default=False, description="Its money is not moved elsewhere.")
    note: Note


class BudgetChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, description="The version you read.")
    name: Name | None = None
    limit_minor: Limit | None = None
    hard: bool | None = None
    protected: bool | None = None
    note: Note


class RetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    note: Note


class WindowOut(BaseModel):
    start: date
    end: date = Field(description="Excluded: the window's last day is the one before.")
    limit_minor: int
    held_minor: int = Field(description="Held for requests not yet executed, not expired.")
    committed_minor: int = Field(description="Reserved by executed actions.")
    estimated_minor: int = Field(
        description="Spend ad platforms reported for days they may still revise."
    )
    confirmed_minor: int = Field(description="Spend on days the platforms no longer revise.")
    used_minor: int = Field(
        description="What the gateway counts: holds of requests without a campaign yet, and "
        "for each ad campaign the larger of its reservations and its spend."
    )
    remaining_minor: int = Field(
        description="Below zero on a soft budget passed with approval, or when campaigns "
        "the product did not reserve for spend past the limit."
    )


class PaceOut(BaseModel):
    """A straight-line forecast from what is used so far: never a measured number. Money set
    aside for days still to come (a running campaign's reservation up to its last day) is
    counted once and not carried forward as a daily rate."""

    model_config = ConfigDict(from_attributes=True)
    classification: Literal["forecast"] = "forecast"
    status: pacing.Status = Field(
        description="not_started and nothing_used carry no forecast; runs_out_early names "
        "the day; spent means the limit is reached."
    )
    days_total: int
    days_elapsed: int = Field(description="Days of the window gone, today included.")
    used_percent: int = Field(description="Whole percent of the limit used, rounded down.")
    threshold: int | None = Field(description="The highest of 50, 80 and 100 reached.")
    daily_rate_minor: int | None = Field(
        description="Used so far for each day gone, without money set aside for days still "
        "to come. Null when there is no rate: nothing is used, or all of it is set aside "
        "for later days."
    )
    runs_out_on: date | None = Field(
        description="The day the limit is reached at this rate, when before the last day."
    )
    projected_used_minor: int | None = Field(
        description="What is used by the window's last day at this rate."
    )


class BudgetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    brand_id: UUID | None
    channel: str | None
    campaign_id: UUID | None
    name: str
    period: str
    starts_on: date
    ends_on: date | None
    time_zone: str
    limit_minor: int
    currency: str
    hard: bool
    protected: bool
    status: str
    version: int
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    retired_at: datetime | None
    retired_by: UUID | None
    current: WindowOut | None = Field(
        default=None,
        description="The window of today in the budget's time zone (its first before it "
        "starts); none after its last day or once retired.",
    )
    pace: PaceOut | None = Field(
        default=None,
        description="How fast the current window is being used, as of today in the "
        "budget's time zone; none without a current window.",
    )


class ReservationOut(BaseModel):
    id: UUID
    action_request_id: UUID
    action_type: str | None = Field(description="None for a request of a brand you cannot see.")
    brand_id: UUID | None
    window_start: date
    window_end: date
    amount_minor: int
    currency: str
    status: usage.ReservationStatus
    over_soft: bool
    expires_at: datetime
    committed_at: datetime | None
    released_at: datetime | None
    release_reason: str | None
    replaces_from: date | None = Field(
        description="A budget change: from this day the campaign's earlier reservations "
        "stop counting."
    )
    applied_at: datetime | None = Field(description="When the platform said the action ran.")
    settled_minor: int | None = Field(
        default=None,
        description="Settled: what the action is now known to cost at most in this window, "
        "counted instead of amount_minor (a WhatsApp broadcast once Meta reported on it).",
    )
    settled_at: datetime | None = None
    created_at: datetime
    replaced_from: date | None = Field(
        default=None,
        description="A later budget change of the same campaign replaces this reservation "
        "from this day: it counts only its days before it (counted_minor).",
    )
    replaced_applied: bool = Field(
        default=False,
        description="Whether the platform said the change replacing it ran; until then the "
        "reservation may still count in full.",
    )
    counted_minor: int | None = Field(
        default=None,
        description="Replaced: what it still counts in its window, as the ledger weighs it.",
    )


class CampaignSpendOut(BaseModel):
    campaign_ref: str | None = Field(
        description="The platform's campaign id; None for a brand you cannot see."
    )
    brand_id: UUID | None
    channel: str | None
    integration_account_id: UUID | None
    reserved_minor: int = Field(
        description="What its reservations count in this window: held and committed, the "
        "earlier ones counted only before the day a budget change replaces them from."
    )
    estimated_minor: int
    confirmed_minor: int
    counted_minor: int = Field(description="The larger of reserved and spent.")
    days: int = Field(description="Days with spend read in this window.")
    last_read_at: datetime | None
    waiting_launch: bool = Field(
        default=False,
        description="Held for a launch the platform has not made yet (waiting for approval "
        "or for the platform): no campaign_ref yet.",
    )
    ad_campaign_id: UUID | None = Field(
        default=None,
        description="A waiting launch: the ad campaign drafted here; None for a brand you "
        "cannot see.",
    )


class RevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    version: int
    name: str
    limit_minor: int
    hard: bool
    protected: bool
    status: str
    loosened: bool
    note: str | None
    changed_by: UUID
    created_at: datetime


def _window(u: usage.WindowUse) -> WindowOut:
    return WindowOut(
        start=u.window.start,
        end=u.window.end,
        limit_minor=u.limit_minor,
        held_minor=u.held_minor,
        committed_minor=u.committed_minor,
        estimated_minor=u.estimated_minor,
        confirmed_minor=u.confirmed_minor,
        used_minor=u.used_minor,
        remaining_minor=u.remaining_minor,
    )


async def _outs(session: AsyncSession, budgets: list[Budget]) -> list[BudgetOut]:
    active = [b for b in budgets if b.status == "active"]
    now = datetime.now(UTC)
    uses = await usage.current(session, active, now)
    out = []
    for b in budgets:
        o = BudgetOut.model_validate(b)
        u = uses.get(b.id)
        pace = (
            PaceOut.model_validate(
                pacing.pace(
                    start=u.window.start,
                    end=u.window.end,
                    limit_minor=u.limit_minor,
                    used_minor=u.used_minor,
                    ahead_minor=u.ahead_minor,
                    spent_minor=u.estimated_minor + u.confirmed_minor,
                    today=usage.today(b.time_zone, now),
                    spent_through=u.spent_through,
                )
            )
            if u
            else None
        )
        out.append(o.model_copy(update={"current": _window(u) if u else None, "pace": pace}))
    return out


async def _out(session: AsyncSession, b: Budget) -> BudgetOut:
    return (await _outs(session, [b]))[0]


@router.get("/budgets", response_model=list[BudgetOut])
async def list_budgets(
    ctx: OrgRead,
    maker: Maker,
    brand_id: Annotated[
        UUID | None, Query(description="Those that bind this brand: its own and the org's.")
    ] = None,
    status: Literal["active", "retired", "all"] = "active",
) -> list[BudgetOut]:
    async with tenant_session(ctx, maker) as session:
        rows = await service.listed(
            session, ctx, brand_id=brand_id, status=None if status == "all" else status
        )
        return await _outs(session, rows)


@router.post("/budgets", response_model=BudgetOut, status_code=201)
async def create_budget(
    body: BudgetIn, ctx: Owner, maker: Maker, sign_in: RecentSignIn
) -> BudgetOut:
    sign_in.require("budget.create")
    async with tenant_session(ctx, maker) as session:
        b = await service.create(session, ctx, service.BudgetIn(**body.model_dump()))
        return await _out(session, b)


@router.get("/budgets/{budget_id}", response_model=BudgetOut)
async def get_budget(budget_id: UUID, ctx: OrgRead, maker: Maker) -> BudgetOut:
    async with tenant_session(ctx, maker) as session:
        return await _out(session, await service.get(session, ctx, budget_id))


@router.get("/budgets/{budget_id}/windows", response_model=list[WindowOut])
async def list_windows(
    budget_id: UUID,
    ctx: OrgRead,
    maker: Maker,
    from_day: Annotated[date | None, Query(alias="from")] = None,
    to_day: Annotated[date | None, Query(alias="to", description="Included.")] = None,
) -> list[WindowOut]:
    """What is held and committed in each window sharing a day with ``from``..``to``, newest
    first (at most 400 days; by default the 90 days up to today)."""
    async with tenant_session(ctx, maker) as session:
        b = await service.get(session, ctx, budget_id)
        return [_window(u) for u in await usage.windows(session, b, from_day, to_day)]


@router.get("/budgets/{budget_id}/reservations", response_model=list[ReservationOut])
async def list_reservations(
    budget_id: UUID,
    ctx: OrgRead,
    maker: Maker,
    window_start: date | None = None,
) -> list[ReservationOut]:
    """The newest 200 reservations against the budget, in one window or any."""
    async with tenant_session(ctx, maker) as session:
        b = await service.get(session, ctx, budget_id)
        found = await usage.reservations(session, b, window_start)
        ids = [r.row.action_request_id for r in found]
        requests = {
            a.id: a
            for a in await session.scalars(select(ActionRequest).where(ActionRequest.id.in_(ids)))
        }
        out = []
        for r in found:
            a = requests.get(r.row.action_request_id)
            seen = a is not None and (ctx.brand_ids is None or a.brand_id in ctx.brand_ids)
            out.append(
                ReservationOut(
                    id=r.row.id,
                    action_request_id=r.row.action_request_id,
                    action_type=a.action_type if seen and a else None,
                    brand_id=a.brand_id if seen and a else None,
                    window_start=r.row.window_start,
                    window_end=r.row.window_end,
                    amount_minor=r.row.amount_minor,
                    currency=r.row.currency,
                    status=r.status,
                    over_soft=r.row.over_soft,
                    expires_at=r.row.expires_at,
                    committed_at=r.row.committed_at,
                    released_at=r.row.released_at,
                    release_reason=r.row.release_reason,
                    replaces_from=r.row.replaces_from,
                    applied_at=r.row.applied_at,
                    settled_minor=r.row.settled_minor,
                    settled_at=r.row.settled_at,
                    created_at=r.row.created_at,
                    replaced_from=r.replaced.from_day if r.replaced else None,
                    replaced_applied=r.replaced.applied if r.replaced else False,
                    counted_minor=r.replaced.counted_minor if r.replaced else None,
                )
            )
        return out


async def _with_accounts(
    session: AsyncSession, b: Budget, window_start: date, found: list[usage.CampaignUse]
) -> list[tuple[usage.CampaignUse, UUID | None]]:
    """A campaign that has only reservations (no spend read yet) takes its brand, channel
    and ad account from the launch or change request its reservations hold for, so money
    held for a simulated account is known to be demo from launch on (rule 8). A launch not
    yet on the platform (``action_request_id``) takes them from its request too, with the
    ad campaign drafted here."""
    missing = [
        c.campaign_ref
        for c in found
        if c.integration_account_id is None and c.campaign_ref is not None
    ]
    by_ref = await usage.requests_of(session, b.id, window_start, missing)
    wanted = set(by_ref.values()) | {
        c.action_request_id for c in found if c.action_request_id is not None
    }
    if not wanted:
        return [(c, None) for c in found]
    requests = {
        a.id: a
        for a in await session.scalars(select(ActionRequest).where(ActionRequest.id.in_(wanted)))
    }
    out: list[tuple[usage.CampaignUse, UUID | None]] = []
    for c in found:
        request_id = (
            c.action_request_id
            if c.campaign_ref is None
            else (by_ref.get(c.campaign_ref) if c.integration_account_id is None else None)
        )
        a = requests.get(request_id) if request_id is not None else None
        target = (a.target_ref or {}) if a else {}
        account = _uuid(target.get("integration_account_id"))
        if a is not None and (account is not None or c.campaign_ref is None):
            c = replace(c, brand_id=a.brand_id, channel=a.channel, integration_account_id=account)
        drafted = _uuid(target.get("ad_campaign_id")) if c.campaign_ref is None else None
        out.append((c, drafted))
    return out


def _uuid(value: object) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except ValueError:
        return None


@router.get("/budgets/{budget_id}/spend", response_model=list[CampaignSpendOut])
async def list_spend(
    budget_id: UUID, ctx: OrgRead, maker: Maker, window_start: date
) -> list[CampaignSpendOut]:
    """The ad campaigns that use up one window of the budget: what is reserved for each,
    what it spent (estimated and confirmed) and what the budget counts."""
    async with tenant_session(ctx, maker) as session:
        b = await service.get(session, ctx, budget_id)
        _, found = await usage.campaigns(session, b, window_start)
        lines = await _with_accounts(session, b, window_start, found)
    out = []
    for c, drafted in lines:
        seen = ctx.brand_ids is None or (c.brand_id is not None and c.brand_id in ctx.brand_ids)
        out.append(
            CampaignSpendOut(
                campaign_ref=c.campaign_ref if seen else None,
                waiting_launch=c.campaign_ref is None,
                ad_campaign_id=drafted if seen else None,
                brand_id=c.brand_id if seen else None,
                channel=c.channel,
                integration_account_id=c.integration_account_id if seen else None,
                reserved_minor=c.reserved_minor,
                estimated_minor=c.estimated_minor,
                confirmed_minor=c.confirmed_minor,
                counted_minor=c.counted_minor,
                days=c.days,
                last_read_at=c.last_read_at,
            )
        )
    return out


@router.get("/budgets/{budget_id}/revisions", response_model=list[RevisionOut])
async def list_revisions(budget_id: UUID, ctx: OrgRead, maker: Maker) -> list[RevisionOut]:
    async with tenant_session(ctx, maker) as session:
        rows: list[BudgetRevision] = await service.revisions(session, ctx, budget_id)
        return [RevisionOut.model_validate(r) for r in rows]


@router.patch("/budgets/{budget_id}", response_model=BudgetOut)
async def change_budget(
    budget_id: UUID, body: BudgetChangeIn, ctx: Govern, maker: Maker, sign_in: RecentSignIn
) -> BudgetOut:
    def may_loosen() -> None:
        if "budget.manage" not in ctx.permissions:
            raise forbidden("budget.manage")
        sign_in.require("budget.loosen")

    async with tenant_session(ctx, maker) as session:
        b = await service.change(
            session,
            ctx,
            budget_id,
            service.BudgetChange(**body.model_dump()),
            may_loosen=may_loosen,
        )
        return await _out(session, b)


@router.post("/budgets/{budget_id}/retire", response_model=BudgetOut)
async def retire_budget(
    budget_id: UUID, body: RetireIn, ctx: Owner, maker: Maker, sign_in: RecentSignIn
) -> BudgetOut:
    sign_in.require("budget.retire")
    async with tenant_session(ctx, maker) as session:
        b = await service.retire(session, ctx, budget_id, body.version, body.note)
        return await _out(session, b)
