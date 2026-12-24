"""Model spend quotas (backlog 2.1.3): each organization's daily and monthly limit and what
it has used. Setting a limit needs ``budget.manage`` (owners). Cost attribution (backlog
2.7.1): the model ledger summed by department, agent, workflow and more."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import Maker, RecentSignIn, require
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, forbidden, not_found
from mos.model_gateway import costs, quota

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["models"])
Read = Annotated[OrgContext, Depends(require("analytics.read"))]
Manage = Annotated[OrgContext, Depends(require("budget.manage"))]


class QuotaOut(BaseModel):
    period: Literal["day", "month"]
    limit_minor: int = Field(description="Minor units of currency (cents for USD).")
    currency: str
    source: Literal["default", "organization", "plan"] = Field(
        description="default: the platform limit, until an owner sets one; plan: the "
        "organization's plan allows less than that (monthly only)."
    )
    used_nanos: int = Field(
        description="Model spend since starts_at in billionths of the currency (ADR-018)."
    )
    exceeded: bool = Field(description="Model calls are refused until resets_at.")
    starts_at: datetime = Field(description="The period's start: a UTC day or month.")
    resets_at: datetime
    set_by: UUID | None
    set_at: datetime | None
    reason: str | None


class QuotaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit_minor: int = Field(ge=0, le=10**11, description="0 turns model calls off.")
    currency: Literal["USD"] = "USD"
    reason: str = Field(min_length=3, max_length=500)


def _defaults(request: Request) -> quota.QuotaDefaults:
    settings: Settings = request.app.state.settings
    return quota.QuotaDefaults(settings.model_daily_quota_minor, settings.model_monthly_quota_minor)


def _out(status: quota.QuotaStatus) -> QuotaOut:
    return QuotaOut(
        period=status.period,
        limit_minor=status.limit_minor,
        currency=status.currency,
        source=status.source,
        used_nanos=status.used_nanos,
        exceeded=status.exceeded,
        starts_at=status.starts_at,
        resets_at=status.resets_at,
        set_by=status.set_by,
        set_at=status.set_at,
        reason=status.reason,
    )


@router.get("/model-quotas", response_model=list[QuotaOut])
async def list_quotas(ctx: Read, request: Request, maker: Maker) -> list[QuotaOut]:
    async with tenant_session(ctx, maker) as session:
        return [_out(s) for s in await quota.statuses(session, ctx, _defaults(request))]


@router.put("/model-quotas/{period}", response_model=QuotaOut)
async def set_quota(
    period: Literal["day", "month"],
    body: QuotaIn,
    ctx: Manage,
    request: Request,
    maker: Maker,
    sign_in: RecentSignIn,
) -> QuotaOut:
    """Lowering a limit takes effect at once. Raising one needs a recent sign-in with a
    second factor (MFA step-up, SECURITY_AND_GOVERNANCE.md §3)."""
    # An organization-wide limit: members limited to some brands cannot change it.
    if ctx.brand_ids is not None:
        raise forbidden("budget.manage")
    async with tenant_session(ctx, maker) as session:
        before = await quota.statuses(session, ctx, _defaults(request))
        try:
            await quota.set_quota(
                session, ctx, period, body.limit_minor, body.currency, body.reason
            )
        except quota.QuotaChangeError as exc:
            raise ProblemError(403, "quota_change_refused", str(exc)) from exc
        # After validation, so only a change that would go through asks for a second factor;
        # raising rolls the change back.
        if body.limit_minor > next(s for s in before if s.period == period).limit_minor:
            sign_in.require("model.quota_raise")
        current = await quota.statuses(session, ctx, _defaults(request))
    return _out(next(s for s in current if s.period == period))


# --- cost attribution ------------------------------------------------------------------------

MAX_REPORT_DAYS = 366


class CostLineOut(BaseModel):
    key: str | None = Field(description="What the cost is attributed to; null: unattributed.")
    currency: str
    cost_nanos: int = Field(description="Billionths of the currency (ADR-018), exact.")
    attempts: int = Field(description="Ledger rows: provider attempts, retries included.")
    generations: int = Field(description="Gateway calls (one agent step, one eval case).")
    input_tokens: int
    output_tokens: int


class CostReportOut(BaseModel):
    start: date
    end: date = Field(description="Inclusive; days are UTC.")
    group_by: costs.GroupBy
    brand_id: UUID | None
    limited_to_brands: bool = Field(
        description="The member sees only their brands' calls, not organization-wide ones."
    )
    classification: Literal["calculated"] = Field(
        default="calculated",
        description="Each call's tokens or pictures priced by its stored price version, the "
        "same as usage.ai_cost (rule 7): a calculation, not a reading.",
    )
    source: Literal["model_usage"] = Field(
        default="model_usage", description="The model gateway's ledger, one row per attempt."
    )
    totals: list[CostLineOut] = Field(description="One per currency; every grouping adds up.")
    lines: list[CostLineOut]


def _line(line: costs.CostLine) -> CostLineOut:
    return CostLineOut(
        key=line.key,
        currency=line.currency,
        cost_nanos=line.cost_nanos,
        attempts=line.attempts,
        generations=line.generations,
        input_tokens=line.input_tokens,
        output_tokens=line.output_tokens,
    )


COSTS_FIRST_YEAR = 2000


@router.get("/costs", response_model=CostReportOut)
async def cost_report(
    ctx: Read,
    maker: Maker,
    start: date,
    end: date,
    group_by: costs.GroupBy = "department",
    brand_id: UUID | None = None,
) -> CostReportOut:
    if end < start or (end - start).days >= MAX_REPORT_DAYS:
        raise ProblemError(
            422, "invalid_period", f"end must be on or after start, within {MAX_REPORT_DAYS} days"
        )
    # A far-away day (9999-12-31) overflowed the day after it (bug t6-3): costs exist only
    # from 2000 up to today.
    if start.year < COSTS_FIRST_YEAR or end > datetime.now(UTC).date() + timedelta(days=1):
        raise ProblemError(
            422,
            "invalid_period",
            f"choose dates from {COSTS_FIRST_YEAR} up to today",
        )
    if brand_id is not None and ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise not_found("brand")
    brand_ids = frozenset({brand_id}) if brand_id is not None else ctx.brand_ids
    since = datetime.combine(start, time.min, UTC)
    until = datetime.combine(end + timedelta(days=1), time.min, UTC)
    async with tenant_session(ctx, maker) as session:
        found = await costs.report(session, since, until, group_by, brand_ids=brand_ids)
    return CostReportOut(
        start=start,
        end=end,
        group_by=group_by,
        brand_id=brand_id,
        limited_to_brands=ctx.brand_ids is not None,
        totals=[_line(t) for t in found.totals],
        lines=[_line(line) for line in found.lines],
    )
