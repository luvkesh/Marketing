"""Channel adaptations (backlog 4.2.2). Reading needs ``brand.read``; writing versions needs
``creative.write`` and stays within the format's limits (422 ``over_format_limit`` naming
every breach; nothing is cut); moving a version is checked by the service
(``mos.creative.adaptations.MOVES``): deciding needs ``content.approve``, a person who
neither wrote the version nor sent it to QA, and a passing QA review of that version."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.core.db import tenant_session
from mos.creative import adaptations as svc
from mos.creative import draft_notes
from mos.creative.models import MAX_ADAPTATION_ASSETS, ChannelAdaptation
from mos.website import trend_flow

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["adaptations"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Status = Literal["draft", "in_qa", "approved", "rejected", "superseded"]
Mode = Literal["reuse", "minor", "convert", "redevelop", "original"]


class AdaptationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    master_content_id: UUID = Field(description="Approved master content.")
    based_on_id: UUID | None = Field(
        default=None, description="The version this one changes; an open draft is superseded."
    )
    channel: str = Field(max_length=20)
    format: str = Field(max_length=30)
    mode: Mode
    copy_: dict[str, str | list[str]] = Field(
        alias="copy",
        default_factory=dict,
        description="Text by field, as GET /format-limits lists them; tags, buttons and "
        "thread posts are lists.",
    )
    asset_version_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_ADAPTATION_ASSETS,
        description="Stored versions of the brand's active assets, in the order shown.",
    )


class AdaptationMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["draft", "in_qa", "approved", "rejected"]
    note: str | None = Field(
        default=None,
        max_length=2000,
        description="Needed to reject, and to return someone else's version to draft.",
    )


class AdaptationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: UUID
    master_content_id: UUID
    brief_id: UUID
    calendar_entry_id: UUID
    channel: str
    format: str
    mode: Mode
    version: int
    status: Status
    copy_: dict[str, str | list[str]] = Field(alias="copy", serialization_alias="copy")
    asset_version_ids: list[UUID]
    data_realm: str
    based_on_id: UUID | None
    author_type: Literal["user", "agent"]
    author_user_id: UUID | None
    agent_execution_id: UUID | None
    submitted_at: datetime | None
    submitted_by_id: UUID | None
    decided_at: datetime | None
    decided_by_id: UUID | None
    decision_note: str | None
    superseded_at: datetime | None
    superseded_by_id: UUID | None
    created_at: datetime
    updated_at: datetime


def _out(row: ChannelAdaptation) -> AdaptationOut:
    return AdaptationOut.model_validate(row)


@router.get("/adaptations", response_model=list[AdaptationOut], response_model_by_alias=True)
async def list_adaptations(
    s: Read,
    maker: Maker,
    master_content_id: UUID | None = None,
    brief_id: UUID | None = None,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AdaptationOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.listed(
            session,
            s.brand_id,
            master_content_id=master_content_id,
            brief_id=brief_id,
            status=status,
            limit=limit,
        )
        return [_out(r) for r in rows]


@router.post(
    "/adaptations", response_model=AdaptationOut, response_model_by_alias=True, status_code=201
)
async def write_adaptation(body: AdaptationIn, s: Write, maker: Maker) -> AdaptationOut:
    """A new draft version for approved master content in one channel format; 409
    ``adaptation_in_progress`` unless it starts from the open draft for the same brief and
    format, which it then supersedes."""
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            body.master_content_id,
            channel=body.channel,
            format=body.format,
            mode=body.mode,
            copy=body.copy_,
            asset_version_ids=body.asset_version_ids,
            based_on_id=body.based_on_id,
        )
        await session.refresh(row)
        return _out(row)


@router.get(
    "/adaptations/{adaptation_id}", response_model=AdaptationOut, response_model_by_alias=True
)
async def get_adaptation(adaptation_id: UUID, s: Read, maker: Maker) -> AdaptationOut:
    async with tenant_session(s.ctx, maker) as session:
        return _out(await svc.get(session, s.brand_id, adaptation_id))


@router.post(
    "/adaptations/{adaptation_id}/status",
    response_model=AdaptationOut,
    response_model_by_alias=True,
)
async def move_adaptation(
    adaptation_id: UUID, body: AdaptationMoveIn, s: Read, maker: Maker, store: Store
) -> AdaptationOut:
    """Send to QA or take back (``creative.write``); approve or reject (``content.approve``,
    a person who neither wrote the version nor sent it to QA; approving needs a passing QA
    review of the version, 409 ``qa_not_passed``, and the master content still approved)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.move(
            session,
            s.ctx,
            s.brand_id,
            adaptation_id,
            target=body.status,
            note=body.note,
            now=datetime.now(UTC),
        )
        if row.status in ("approved", "rejected"):
            # Deciding settles the notes still open on it.
            await draft_notes.close(session, s.ctx, row)
        if row.status == "approved":
            # A trend page goes on by itself after each approval (backlog 6.9.3).
            await trend_flow.after_approval(session, store, s.brand_id, row.calendar_entry_id)
        await session.refresh(row)
        return _out(row)
