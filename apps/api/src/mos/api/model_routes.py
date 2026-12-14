"""Model spend quotas (backlog 2.1.3): each organization's daily and monthly limit and what
it has used. Setting a limit needs ``budget.manage`` (owners)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import Maker, require
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, forbidden
from mos.model_gateway import quota

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["models"])
Read = Annotated[OrgContext, Depends(require("analytics.read"))]
Manage = Annotated[OrgContext, Depends(require("budget.manage"))]


class QuotaOut(BaseModel):
    period: Literal["day", "month"]
    limit_minor: int = Field(description="Minor units of currency (cents for USD).")
    currency: str
    source: Literal["default", "organization"] = Field(
        description="default: the platform limit, until an owner sets one."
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
    period: Literal["day", "month"], body: QuotaIn, ctx: Manage, request: Request, maker: Maker
) -> QuotaOut:
    # An organization-wide limit: members limited to some brands cannot change it.
    if ctx.brand_ids is not None:
        raise forbidden("budget.manage")
    async with tenant_session(ctx, maker) as session:
        try:
            await quota.set_quota(
                session, ctx, period, body.limit_minor, body.currency, body.reason
            )
        except quota.QuotaChangeError as exc:
            raise ProblemError(403, "quota_change_refused", str(exc)) from exc
        current = await quota.statuses(session, ctx, _defaults(request))
    return _out(next(s for s in current if s.period == period))
