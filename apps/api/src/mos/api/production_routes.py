"""Content production (backlog 4.1.4). Reading needs ``brand.read``; asking needs
``creative.write`` and a person. The ``ContentProduction`` workflow does the rest: the
copywriter writes, QA checks and the Brand Guardian review each version, and the result
waits in QA for a person to approve (``ready``) or, after three failed cycles, for a
person to take over (``escalated``)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.creative import production as svc

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["content production"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Status = Literal["requested", "writing", "reviewing", "ready", "escalated", "failed"]


class ProductionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brief_id: UUID = Field(description="An approved brief with no version being written.")


class ProductionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    brief_id: UUID
    status: Status
    cycles: int = Field(description="Versions written so far (at most 3).")
    master_content_id: UUID | None = Field(description="The newest version written.")
    reason: str | None = Field(description="Why it escalated or failed.")
    workflow_instance_id: UUID | None
    requested_by: UUID
    data_realm: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


@router.get("/content-productions", response_model=list[ProductionOut])
async def list_productions(
    s: Read,
    maker: Maker,
    brief_id: UUID | None = None,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ProductionOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.listed(session, s.brand_id, brief_id=brief_id, status=status, limit=limit)
        return [ProductionOut.model_validate(r) for r in rows]


@router.post("/content-productions", response_model=ProductionOut, status_code=202)
async def request_production(body: ProductionIn, s: Write, maker: Maker) -> ProductionOut:
    """Asks for master content; 409 ``brief_not_approved``, ``production_in_progress`` or
    ``content_in_progress``. The workflow starts from the outbox event."""
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.request(session, s.ctx, s.brand_id, body.brief_id)
        await session.refresh(row)
        return ProductionOut.model_validate(row)


@router.get("/content-productions/{production_id}", response_model=ProductionOut)
async def get_production(production_id: UUID, s: Read, maker: Maker) -> ProductionOut:
    async with tenant_session(s.ctx, maker) as session:
        return ProductionOut.model_validate(await svc.get(session, s.brand_id, production_id))
