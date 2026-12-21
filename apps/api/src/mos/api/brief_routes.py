"""Content briefs (backlog 4.1.1). Reading needs ``brand.read``; writing and editing drafts
need ``creative.write``; moving a version is checked by the service
(``mos.creative.briefs.MOVES``): deciding needs ``content.approve`` and a person who did not
write or submit the version."""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.brand.models import ApprovedClaim
from mos.core.db import tenant_session
from mos.creative import auto_posts, photo_posts
from mos.creative import briefs as svc
from mos.creative.models import (
    MAX_BRIEF_CLAIMS,
    MAX_BRIEF_INSPIRATIONS,
    MAX_KEY_MESSAGES,
    ContentBrief,
)
from mos.website import trend_flow

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["briefs"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Status = Literal["draft", "in_review", "approved", "rejected", "superseded"]
KeyMessage = Annotated[str, Field(min_length=1, max_length=500)]


class _BriefFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(default="", min_length=1, max_length=300)
    audience_segment_id: UUID | None = None
    key_messages: list[KeyMessage] = Field(default_factory=list, max_length=MAX_KEY_MESSAGES)
    claim_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_BRIEF_CLAIMS,
        description="Approved claims of the brand, valid on the planned day and not expired.",
    )
    inspiration_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_BRIEF_INSPIRATIONS,
        description="The brand's inspirations the content must cover.",
    )
    cta: str | None = Field(default=None, max_length=200)
    due_on: date | None = Field(default=None, description="On or before the planned day.")
    notes: str | None = Field(default=None, max_length=4000)

    def given(self) -> dict[str, Any]:
        """Only the fields the request named (a missing field keeps its value)."""
        return {f: getattr(self, f) for f in self.model_fields_set if f in svc.EDITABLE}


class BriefIn(_BriefFields):
    """Fields left out come from ``based_on_id`` or else from the calendar entry."""

    calendar_entry_id: UUID
    based_on_id: UUID | None = None


class BriefPatch(_BriefFields):
    pass


class BriefMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["draft", "in_review", "approved", "rejected"]
    note: str | None = Field(
        default=None,
        max_length=2000,
        description="Needed to reject, and to send someone else's version back to draft.",
    )


class BriefClaimOut(BaseModel):
    id: UUID
    claim_text: str
    valid_to: date | None


class BriefOut(BaseModel):
    id: UUID
    calendar_entry_id: UUID
    version: int
    status: Status
    objective_id: UUID
    kpi_key: str
    channel: str
    format: str
    topic: str
    audience_segment_id: UUID | None
    key_messages: list[str]
    claim_ids: list[UUID]
    claims: list[BriefClaimOut] = Field(description="The named claims, in the brief's order.")
    inspiration_ids: list[UUID]
    cta: str | None
    due_on: date | None
    notes: str | None
    data_realm: str
    based_on_id: UUID | None
    created_by_type: str
    created_by_id: UUID | None
    submitted_at: datetime | None
    submitted_by_id: UUID | None
    decided_at: datetime | None
    decided_by_id: UUID | None
    decision_note: str | None
    superseded_at: datetime | None
    superseded_by_id: UUID | None
    created_at: datetime
    updated_at: datetime


def _out(brief: ContentBrief, claims: dict[UUID, ApprovedClaim]) -> BriefOut:
    named = [claims[i] for i in brief.claim_ids if i in claims]
    return BriefOut(
        **{f: getattr(brief, f) for f in BriefOut.model_fields if f != "claims"},
        claims=[
            BriefClaimOut(id=c.id, claim_text=c.claim_text, valid_to=c.valid_to) for c in named
        ],
    )


@router.get("/briefs", response_model=list[BriefOut])
async def list_briefs(
    s: Read,
    maker: Maker,
    calendar_entry_id: UUID | None = None,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[BriefOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.listed(
            session, s.brand_id, calendar_entry_id=calendar_entry_id, status=status, limit=limit
        )
        claims = await svc.claims_of(session, rows)
        return [_out(b, claims) for b in rows]


@router.post("/briefs", response_model=BriefOut, status_code=201)
async def draft_brief(body: BriefIn, s: Write, maker: Maker) -> BriefOut:
    """A new draft version of a calendar entry's brief; 409 ``brief_in_progress`` while
    another version is being written or reviewed."""
    async with tenant_session(s.ctx, maker) as session:
        brief = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            body.calendar_entry_id,
            based_on_id=body.based_on_id,
            values=body.given(),
        )
        await session.refresh(brief)
        return _out(brief, await svc.claims_of(session, [brief]))


@router.get("/briefs/{brief_id}", response_model=BriefOut)
async def get_brief(brief_id: UUID, s: Read, maker: Maker) -> BriefOut:
    async with tenant_session(s.ctx, maker) as session:
        brief = await svc.get(session, s.brand_id, brief_id)
        return _out(brief, await svc.claims_of(session, [brief]))


@router.patch("/briefs/{brief_id}", response_model=BriefOut)
async def edit_brief(brief_id: UUID, body: BriefPatch, s: Write, maker: Maker) -> BriefOut:
    """Drafts only (409 ``brief_not_draft``)."""
    async with tenant_session(s.ctx, maker) as session:
        brief = await svc.update(session, s.ctx, s.brand_id, brief_id, body.given())
        await session.refresh(brief)
        return _out(brief, await svc.claims_of(session, [brief]))


@router.post("/briefs/{brief_id}/status", response_model=BriefOut)
async def move_brief(
    brief_id: UUID, body: BriefMoveIn, s: Read, maker: Maker, store: Store
) -> BriefOut:
    """Send for review (``creative.write``; needs a key message and usable claims), take
    back to draft, approve or reject (``content.approve``, a person other than the author
    and the submitter; rejecting needs a note). Approving supersedes the entry's earlier
    approved brief."""
    async with tenant_session(s.ctx, maker) as session:
        brief = await svc.move(
            session,
            s.ctx,
            s.brand_id,
            brief_id,
            target=body.status,
            note=body.note,
            now=datetime.now(UTC),
        )
        if brief.status == "approved":
            # A trend page goes on by itself after each approval (backlog 6.9.3).
            await trend_flow.after_approval(session, store, s.brand_id, brief.calendar_entry_id)
            # So does a post from a picture (backlog S.4).
            await photo_posts.after_approval(session, s.brand_id, brief.calendar_entry_id)
            # And a post the AI team makes (mos.creative.auto_posts).
            await auto_posts.after_approval(session, s.brand_id, brief.calendar_entry_id)
        await session.refresh(brief)
        return _out(brief, await svc.claims_of(session, [brief]))
