"""Adaptation production (backlog 4.2.2). Reading needs ``brand.read``; asking needs
``creative.write`` and a person. The ``AdaptationProduction`` workflow does the rest: the
social writer adapts approved master content to each format asked for, QA checks and the
Brand Guardian review each adaptation, and the results wait in QA for a person to approve
(``ready``) or, when a format still fails after three cycles, for a person to take over
(``escalated``)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.creative import adaptation_production as svc
from mos.creative.models import MAX_ADAPTATION_ASSETS, MAX_PRODUCTION_TARGETS

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["adaptation production"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Status = Literal["requested", "writing", "reviewing", "ready", "escalated", "failed"]


class TargetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: str = Field(max_length=30)
    format: str = Field(max_length=30)
    asset_version_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_ADAPTATION_ASSETS,
        description="Stored versions of the brand's active assets to show, in order.",
    )


class AdaptationProductionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    master_content_id: UUID = Field(description="Approved master content.")
    targets: list[TargetIn] = Field(min_length=1, max_length=MAX_PRODUCTION_TARGETS)


class TargetOut(BaseModel):
    channel: str
    format: str
    asset_version_ids: list[UUID]
    adaptation_id: UUID | None = Field(description="The newest adaptation written.")
    state: Literal["pending", "reviewing", "passed"] = Field(
        description="pending: to write (again, when problems are listed); reviewing: its "
        "checks passed and the Brand Guardian reviews it next; passed: it waits in QA."
    )
    problems: list[str] = Field(description="What the last attempt's checks or review found.")
    note: str | None = Field(default=None, description="Why it passed without an AI review.")


class AdaptationProductionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    master_content_id: UUID
    status: Status
    cycles: int = Field(description="Cycles of writing so far (at most 3).")
    targets: list[TargetOut]
    reason: str | None = Field(description="Why it escalated or failed.")
    workflow_instance_id: UUID | None
    requested_by: UUID
    data_realm: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


@router.get("/adaptation-productions", response_model=list[AdaptationProductionOut])
async def list_adaptation_productions(
    s: Read,
    maker: Maker,
    master_content_id: UUID | None = None,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AdaptationProductionOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.listed(
            session, s.brand_id, master_content_id=master_content_id, status=status, limit=limit
        )
        return [AdaptationProductionOut.model_validate(r) for r in rows]


@router.post("/adaptation-productions", response_model=AdaptationProductionOut, status_code=202)
async def request_adaptation_production(
    body: AdaptationProductionIn, s: Write, maker: Maker
) -> AdaptationProductionOut:
    """Asks for adaptations; 422 ``unknown_format``, ``duplicate_target``,
    ``asset_not_usable`` or ``assets_unfit`` (the assets break the format's media limits or
    have no licence for the day it goes out; ``detail`` names each), 409
    ``master_not_approved``, ``entry_cancelled``, ``production_in_progress`` or
    ``adaptation_in_progress``. The workflow starts from the outbox event."""
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.request(
            session,
            s.ctx,
            s.brand_id,
            body.master_content_id,
            [svc.TargetIn(t.channel, t.format, tuple(t.asset_version_ids)) for t in body.targets],
        )
        await session.refresh(row)
        return AdaptationProductionOut.model_validate(row)


@router.get("/adaptation-productions/{production_id}", response_model=AdaptationProductionOut)
async def get_adaptation_production(
    production_id: UUID, s: Read, maker: Maker
) -> AdaptationProductionOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.get(session, s.brand_id, production_id)
        return AdaptationProductionOut.model_validate(row)
