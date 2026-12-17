"""Conversations beyond the brand's own accounts (backlog E6.8): the communities the brand
watches and their rules (6.8.1). Reading needs ``brand.read``; adding a community or
changing its rules needs ``actions.execute``, the permission the brand's replies there need.
A person enters the rules; an agent never does."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.community import sources
from mos.community.models import (
    MAX_DAILY_REPLIES,
    MAX_SOURCE_TERMS,
    SOURCE_PLATFORMS,
    SOURCE_STATUSES,
)
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["conversations"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
SourcePlatform = Literal[SOURCE_PLATFORMS]  # type: ignore[valid-type]
SourceStatus = Literal[SOURCE_STATUSES]  # type: ignore[valid-type]
SourceRealm = Literal["live", "demo"]
Term = Annotated[str, Field(min_length=1, max_length=100)]


class CommunityRulesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    links_allowed: bool = Field(description="The community allows links in replies.")
    replies_welcome: bool = Field(description="The community welcomes replies from brands.")
    ai_replies_allowed: bool = Field(description="The community allows AI-written replies.")
    note: str | None = Field(None, max_length=2000, description="The rules as written there.")
    daily_reply_cap: int = Field(3, ge=1, le=MAX_DAILY_REPLIES)


class CommunitySourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    platform: SourcePlatform
    realm: SourceRealm = "live"
    place: str | None = Field(None, max_length=200)
    terms: list[Term] = Field(default_factory=list, max_length=MAX_SOURCE_TERMS)
    rules: CommunityRulesIn


class CommunitySourceChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: list[Term] | None = Field(None, max_length=MAX_SOURCE_TERMS)
    rules: CommunityRulesIn | None = None
    status: SourceStatus | None = None


class CommunitySourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    platform: SourcePlatform
    reader: str = Field(description="The read connector it is read with.")
    place: str | None
    terms: list[str]
    links_allowed: bool
    replies_welcome: bool
    ai_replies_allowed: bool
    rules_note: str | None
    daily_reply_cap: int
    rules_set_by: UUID
    rules_set_at: datetime
    status: SourceStatus
    data_realm: str
    created_by: UUID
    created_at: datetime


class CommunityPlaceOut(BaseModel):
    label: str
    pattern: str
    required: bool
    example: str


class CommunityPlatformOut(BaseModel):
    platform: SourcePlatform
    realm: SourceRealm
    available: bool
    name: str | None
    place: CommunityPlaceOut | None
    posting: Literal["api", "person"] | None = Field(
        description="api: replies go through the platform's API once approved; person: a "
        "person posts the draft and pastes the link."
    )
    ai_replies: bool | None = Field(description="False where AI-written answers are banned.")
    missing: str | None = Field(description="What the owner must supply first, if anything.")


def _rules(body: CommunityRulesIn) -> sources.Rules:
    return sources.Rules(
        links_allowed=body.links_allowed,
        replies_welcome=body.replies_welcome,
        ai_replies_allowed=body.ai_replies_allowed,
        note=body.note,
        daily_reply_cap=body.daily_reply_cap,
    )


@router.get("/brands/{brand_id}/community-platforms", response_model=list[CommunityPlatformOut])
async def community_platforms(s: Read) -> Any:
    """Where a community can be watched, in each realm, or what is missing first."""
    out = []
    for o in sources.offered():
        p = o.profile
        out.append(
            CommunityPlatformOut(
                platform=o.platform,
                realm=o.realm,
                available=p is not None,
                name=p.name if p else None,
                place=CommunityPlaceOut(**vars(p.place)) if p and p.place else None,
                posting=p.posting if p else None,
                ai_replies=p.ai_replies if p else None,
                missing=o.missing,
            )
        )
    return out


@router.get("/brands/{brand_id}/community-sources", response_model=list[CommunitySourceOut])
async def list_sources(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await sources.listed(session, s.brand_id)


@router.post(
    "/brands/{brand_id}/community-sources", response_model=CommunitySourceOut, status_code=201
)
async def add_source(body: CommunitySourceIn, s: Manage, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await sources.add(
            session,
            s.ctx,
            s.brand_id,
            name=body.name,
            platform=body.platform,
            realm=body.realm,
            place=body.place,
            terms=list(body.terms),
            rules=_rules(body.rules),
        )


@router.get("/brands/{brand_id}/community-sources/{source_id}", response_model=CommunitySourceOut)
async def get_source(source_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await sources.get(session, s.brand_id, source_id)


@router.patch("/brands/{brand_id}/community-sources/{source_id}", response_model=CommunitySourceOut)
async def change_source(
    source_id: UUID, body: CommunitySourceChangeIn, s: Manage, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await sources.change(
            session,
            s.ctx,
            s.brand_id,
            source_id,
            terms=list(body.terms) if body.terms is not None else None,
            rules=_rules(body.rules) if body.rules is not None else None,
            status=body.status,
        )
