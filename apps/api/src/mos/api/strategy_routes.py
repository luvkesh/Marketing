"""Marketing strategy versions (backlog 3.4.1). Reading needs ``knowledge.read``; drafting
and editing need ``planning.write``; moving a version is checked by the service
(``mos.planning.strategy.MOVES``): approving needs ``strategy.approve`` and a person other
than the author, except for a one-person team (ADR-030, ``self_approve``)."""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.timezones import known_zone
from mos.planning import strategy as svc
from mos.planning.models import MarketingStrategy
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["strategy"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Status = Literal["draft", "in_review", "approved", "superseded"]


class PillarIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=40, description="lower_snake_case, unique.")
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    mix_target_pct: int | None = Field(
        default=None, ge=0, le=100, description="Share of content; on every pillar or none."
    )


class PillarOut(BaseModel):
    key: str
    name: str
    description: str | None
    mix_target_pct: int | None


class StrategyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_start: date
    period_end: date = Field(description="Included.")
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=20000)
    pillars: list[PillarIn] = Field(default_factory=list, max_length=svc.MAX_PILLARS)
    objective_ids: list[UUID] = Field(default_factory=list, max_length=svc.MAX_OBJECTIVES)
    based_on_id: UUID | None = Field(
        default=None, description="The version this draft starts from (history and diff)."
    )


class StrategyCopyIn(BaseModel):
    """Starts the next version of a period from an existing version's content."""

    model_config = ConfigDict(extra="forbid")
    from_id: UUID


class StrategyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=200)
    summary: str | None = Field(default=None, min_length=1, max_length=20000)
    pillars: list[PillarIn] | None = Field(default=None, max_length=svc.MAX_PILLARS)
    objective_ids: list[UUID] | None = Field(default=None, max_length=svc.MAX_OBJECTIVES)


class StrategyMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["draft", "in_review", "approved"]
    note: str | None = Field(
        default=None,
        min_length=3,
        max_length=1000,
        description="Required to send someone else's version back to draft.",
    )
    self_approve: bool = Field(
        default=False,
        description="The writer approves their own version: only when no other active member"
        " who can see the brand may approve strategies (ADR-030). Recorded as self-approved.",
    )


class StrategyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    period_start: date
    period_end: date
    version: int
    title: str
    summary: str
    pillars: list[PillarOut]
    objective_ids: list[UUID]
    status: Status
    data_realm: str
    based_on_id: UUID | None
    created_by_type: str
    created_by_id: UUID | None
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    submitted_by_id: UUID | None
    review_note: str | None
    approved_at: datetime | None
    approved_by_id: UUID | None
    superseded_at: datetime | None
    superseded_by_id: UUID | None
    self_approved: bool = Field(default=False, description="Approved by its own writer.")
    you_may_self_approve: bool = Field(
        default=False,
        description="The caller wrote this version in review and nobody else may approve it:"
        " approve it with self_approve (ADR-030). Checked in code.",
    )


async def _out(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, rows: Sequence[MarketingStrategy]
) -> list[StrategyOut]:
    own_in_review = any(
        r.status == "in_review" and ctx.actor_id is not None and r.created_by_id == ctx.actor_id
        for r in rows
    )
    alone = (
        own_in_review
        and svc.APPROVE in ctx.permissions
        and await svc.nobody_else(session, ctx, brand_id)
    )
    return [
        StrategyOut.model_validate(r).model_copy(
            update={
                "self_approved": svc.self_approved(r),
                "you_may_self_approve": svc.may_self_approve(ctx, r, alone=alone),
            }
        )
        for r in rows
    ]


def _pillars(items: list[PillarIn]) -> list[svc.Pillar]:
    return [svc.Pillar(p.key, p.name, p.description, p.mix_target_pct) for p in items]


@router.get("/strategies", response_model=list[StrategyOut])
async def list_strategies(
    s: Read,
    maker: Maker,
    period_start: date | None = None,
    period_end: date | None = None,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[StrategyOut]:
    """Newest period first, then newest version first."""
    if (period_start is None) != (period_end is None):
        raise ProblemError(
            422, "validation_failed", "give both period_start and period_end, or neither"
        )
    query = select(MarketingStrategy).where(MarketingStrategy.brand_id == s.brand_id)
    if period_start is not None and period_end is not None:
        query = query.where(
            MarketingStrategy.period_start == period_start,
            MarketingStrategy.period_end == period_end,
        )
    if status is not None:
        query = query.where(MarketingStrategy.status == status)
    async with tenant_session(s.ctx, maker) as session:
        rows = await session.scalars(
            query.order_by(
                MarketingStrategy.period_start.desc(),
                MarketingStrategy.period_end.desc(),
                MarketingStrategy.version.desc(),
            ).limit(limit)
        )
        return await _out(session, s.ctx, s.brand_id, list(rows))


@router.get("/strategies/current", response_model=list[StrategyOut])
async def current_strategies(s: Read, maker: Maker, on: date | None = None) -> list[StrategyOut]:
    """The approved strategies covering a day (by default today in the business's time zone,
    the day the page calls "today"), shortest period first: a quarter's strategy before the
    year's."""
    async with tenant_session(s.ctx, maker) as session:
        if on is None:
            brand = await session.get(Brand, s.brand_id)
            if brand is None:
                raise not_found("brand")
            on = datetime.now(UTC).astimezone(known_zone(brand.timezone)).date()
        rows = await svc.covering(session, s.brand_id, on)
        return await _out(session, s.ctx, s.brand_id, rows)


@router.post("/strategies", response_model=StrategyOut, status_code=201)
async def draft_strategy(body: StrategyIn, s: Write, maker: Maker) -> StrategyOut:
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        strategy = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            period_start=body.period_start,
            period_end=body.period_end,
            title=body.title,
            summary=body.summary,
            pillars=_pillars(body.pillars),
            objective_ids=body.objective_ids,
            based_on_id=body.based_on_id,
        )
        await session.refresh(strategy)
        return (await _out(session, s.ctx, s.brand_id, [strategy]))[0]


@router.post("/strategies/copy", response_model=StrategyOut, status_code=201)
async def copy_strategy(body: StrategyCopyIn, s: Write, maker: Maker) -> StrategyOut:
    """A new draft for the same period with the content of ``from_id``."""
    async with tenant_session(s.ctx, maker) as session:
        source = await svc.get(session, s.brand_id, body.from_id)
        strategy = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            period_start=source.period_start,
            period_end=source.period_end,
            title=source.title,
            summary=source.summary,
            pillars=[
                svc.Pillar(p["key"], p["name"], p.get("description"), p.get("mix_target_pct"))
                for p in source.pillars
            ],
            objective_ids=source.objective_ids,
            based_on_id=source.id,
        )
        await session.refresh(strategy)
        return (await _out(session, s.ctx, s.brand_id, [strategy]))[0]


@router.get("/strategies/{strategy_id}", response_model=StrategyOut)
async def get_strategy(strategy_id: UUID, s: Read, maker: Maker) -> StrategyOut:
    async with tenant_session(s.ctx, maker) as session:
        found = await svc.get(session, s.brand_id, strategy_id)
        return (await _out(session, s.ctx, s.brand_id, [found]))[0]


@router.patch("/strategies/{strategy_id}", response_model=StrategyOut)
async def edit_strategy(
    strategy_id: UUID, body: StrategyPatch, s: Write, maker: Maker
) -> StrategyOut:
    async with tenant_session(s.ctx, maker) as session:
        strategy = await svc.update(
            session,
            s.ctx,
            s.brand_id,
            strategy_id,
            title=body.title,
            summary=body.summary,
            pillars=None if body.pillars is None else _pillars(body.pillars),
            objective_ids=body.objective_ids,
        )
        await session.refresh(strategy)
        return (await _out(session, s.ctx, s.brand_id, [strategy]))[0]


@router.post("/strategies/{strategy_id}/status", response_model=StrategyOut)
async def move_strategy(
    strategy_id: UUID, body: StrategyMoveIn, s: Read, maker: Maker
) -> StrategyOut:
    async with tenant_session(s.ctx, maker) as session:
        strategy = await svc.move(
            session,
            s.ctx,
            s.brand_id,
            strategy_id,
            target=body.status,
            note=body.note,
            now=datetime.now(UTC),
            self_approve=body.self_approve,
        )
        await session.refresh(strategy)
        return (await _out(session, s.ctx, s.brand_id, [strategy]))[0]
