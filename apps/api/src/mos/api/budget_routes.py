"""Budgets (backlog 7.1.1): the organization's spending limits, set by people only.

Making a budget, raising its limit, making it soft, taking its protection off or retiring
it needs ``budget.manage`` (owners) and a sign-in with a second factor in the last few
minutes; lowering a limit, making a budget hard or protected, or renaming it needs
``governance.manage``. Every member can read the budgets of the brands they work on.
"""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import Maker, RecentSignIn, require
from mos.budget import service
from mos.budget.models import MAX_LIMIT_MINOR, PERIODS, Budget, BudgetRevision
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import forbidden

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
    currency: str = Field(pattern=r"^[A-Z]{3}$")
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


def _out(b: Budget) -> BudgetOut:
    return BudgetOut.model_validate(b)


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
        return [_out(b) for b in rows]


@router.post("/budgets", response_model=BudgetOut, status_code=201)
async def create_budget(
    body: BudgetIn, ctx: Owner, maker: Maker, sign_in: RecentSignIn
) -> BudgetOut:
    sign_in.require("budget.create")
    async with tenant_session(ctx, maker) as session:
        b = await service.create(session, ctx, service.BudgetIn(**body.model_dump()))
        return _out(b)


@router.get("/budgets/{budget_id}", response_model=BudgetOut)
async def get_budget(budget_id: UUID, ctx: OrgRead, maker: Maker) -> BudgetOut:
    async with tenant_session(ctx, maker) as session:
        return _out(await service.get(session, ctx, budget_id))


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
        return _out(b)


@router.post("/budgets/{budget_id}/retire", response_model=BudgetOut)
async def retire_budget(
    budget_id: UUID, body: RetireIn, ctx: Owner, maker: Maker, sign_in: RecentSignIn
) -> BudgetOut:
    sign_in.require("budget.retire")
    async with tenant_session(ctx, maker) as session:
        return _out(await service.retire(session, ctx, budget_id, body.version, body.note))
