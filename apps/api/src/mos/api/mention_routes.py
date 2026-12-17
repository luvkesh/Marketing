"""Unlinked brand mentions (backlog 6.10.5): threads found in the communities the brand
watches that name it without linking to its sites, each with an outreach draft. Reading
needs ``brand.read``; finding, editing a draft and saying what became of it need
``actions.execute``, like the brand's community sources. Nothing here sends anything."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.community import mentions
from mos.community.mention_models import MAX_DRAFT, MAX_MENTION_NOTE, MENTION_STATUSES
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["conversations"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
MentionStatus = Literal[MENTION_STATUSES]  # type: ignore[valid-type]


class MentionsFoundOut(BaseModel):
    new: int = Field(description="Mentions found now, each with a draft.")
    linked: int = Field(description="Threads that name the brand and already link to it.")
    scanned: int = Field(description="Found threads read for the brand this time.")


class BrandMentionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    thread_id: UUID
    matched: str = Field(description="What named the brand: name:… or domain:….")
    excerpt: str = Field(description="The words around it.")
    link_url: str | None = Field(description="The page the draft asks for a link to.")
    draft: str = Field(description="For a person to send themselves; never sent by us.")
    rule: str
    found_at: datetime
    edited_by: UUID | None
    status: MentionStatus
    note: str | None
    decided_by: UUID | None
    decided_at: datetime | None
    data_realm: str


class MentionDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: str = Field(min_length=1, max_length=MAX_DRAFT)


class MentionStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: MentionStatus
    note: str | None = Field(
        None, max_length=MAX_MENTION_NOTE, description="Where it was sent, or why not."
    )


@router.post("/brands/{brand_id}/brand-mentions/find", response_model=MentionsFoundOut)
async def find_mentions(s: Manage, maker: Maker) -> Any:
    """Read the found threads for the brand's name and sites' domains. A thread that names
    the brand without a link to its sites becomes a mention with a draft, once."""
    async with tenant_session(s.ctx, maker) as session:
        found = await mentions.find(session, s.ctx, s.brand_id)
        return MentionsFoundOut(**vars(found))


@router.get("/brands/{brand_id}/brand-mentions", response_model=list[BrandMentionOut])
async def list_mentions(
    s: Read, maker: Maker, status: Annotated[MentionStatus | None, Query()] = None
) -> Any:
    """Newest first (at most 200)."""
    async with tenant_session(s.ctx, maker) as session:
        return await mentions.listed(session, s.brand_id, status=status)


@router.get("/brands/{brand_id}/brand-mentions/{mention_id}", response_model=BrandMentionOut)
async def get_mention(mention_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await mentions.get(session, s.brand_id, mention_id)


@router.put("/brands/{brand_id}/brand-mentions/{mention_id}/draft", response_model=BrandMentionOut)
async def edit_mention_draft(
    mention_id: UUID, body: MentionDraftIn, s: Manage, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await mentions.edit(session, s.ctx, s.brand_id, mention_id, body.draft)


@router.post(
    "/brands/{brand_id}/brand-mentions/{mention_id}/status", response_model=BrandMentionOut
)
async def set_mention_status(
    mention_id: UUID, body: MentionStatusIn, s: Manage, maker: Maker
) -> Any:
    """Say what became of it. "contacted" means a person sent the draft themselves."""
    async with tenant_session(s.ctx, maker) as session:
        return await mentions.decide(session, s.ctx, s.brand_id, mention_id, body.status, body.note)
