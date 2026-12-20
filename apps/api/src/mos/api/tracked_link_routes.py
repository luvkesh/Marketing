"""Tracked links and the brand's link page (backlog P.1.5, ``mos.paylinks.links``).

Reading needs ``analytics.read``; making, archiving and choosing what the link page shows
``planning.write``. The public addresses have no sign-in: a signed token names the link or
the brand and grants nothing but being sent on (counted) or reading the link page.
"""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import not_found
from mos.paylinks import links, service, tokens
from mos.paylinks.models import TrackedLink

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["tracked links"])
public_router = APIRouter(prefix="/api/v1/pay", tags=["tracked links"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Token = Annotated[
    str, Path(min_length=tokens.LENGTH, max_length=tokens.LENGTH, pattern=r"^[A-Za-z0-9_-]+$")
]
CLICKS = (
    "Times the link's address was asked for. Link previews made by messaging apps count "
    "too, so this is a ceiling, not a count of people."
)


class TrackedLinkOut(BaseModel):
    id: UUID
    code: str = Field(description="Sent on as utm_content, so orders can be traced to it.")
    name: str
    placement: service.Placement
    url: str = Field(description="Where it leads, as entered.")
    destination: str = Field(
        description="Where a visitor is sent: the address with our UTM values."
    )
    go_url: str = Field(description="The address to share: it counts the click and sends on.")
    campaign_id: UUID | None
    on_bio: bool
    status: service.Status
    clicks: int = Field(description=CLICKS)
    created_by: UUID | None
    created_at: datetime
    archived_at: datetime | None


class BioPageOut(BaseModel):
    url: str = Field(description="The brand's link page, for an Instagram bio.")
    links: list[TrackedLinkOut]


class PublicBioLinkOut(BaseModel):
    name: str
    go_url: str


class PublicBioOut(BaseModel):
    brand: str
    links: list[PublicBioLinkOut]


class FollowOut(BaseModel):
    url: str


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _go_url(settings: Settings, row: TrackedLink) -> str:
    token = tokens.token(
        settings.payment_link_token_key, row.organization_id, row.id, tokens.GO_PURPOSE
    )
    return f"{settings.payment_page_base}/go/{token}"


def _bio_url(settings: Settings, org_id: UUID, brand_id: UUID) -> str:
    token = tokens.token(settings.payment_link_token_key, org_id, brand_id, tokens.BIO_PURPOSE)
    return f"{settings.payment_page_base}/links/{token}"


def _out(settings: Settings, row: TrackedLink, clicks: int) -> TrackedLinkOut:
    return TrackedLinkOut(
        id=row.id,
        code=row.code,
        name=row.name,
        placement=row.placement,
        url=row.url,
        destination=links.tagged(row),
        go_url=_go_url(settings, row),
        campaign_id=row.campaign_id,
        on_bio=row.on_bio,
        status=row.status,
        clicks=clicks,
        created_by=row.created_by,
        created_at=row.created_at,
        archived_at=row.archived_at,
    )


@router.post("/tracked-links", response_model=TrackedLinkOut, status_code=201)
async def create_tracked_link(
    body: links.LinkIn, s: Write, request: Request, maker: Maker
) -> TrackedLinkOut:
    """Make a link. 422 ``invalid_url`` (HTTPS only), ``unknown_campaign``; 409
    ``bio_full``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await links.create(session, s.ctx, s.brand_id, body)
        return _out(_settings(request), row, 0)


@router.get("/tracked-links", response_model=list[TrackedLinkOut])
async def list_tracked_links(
    s: Read,
    request: Request,
    maker: Maker,
    status: Annotated[service.Status | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TrackedLinkOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await links.listed(session, s.brand_id, status=status, limit=limit, offset=offset)
        clicks = await links.clicks(session, s.brand_id, [r.id for r in rows])
        return [_out(_settings(request), r, clicks.get(r.id, 0)) for r in rows]


@router.get("/tracked-links/{link_id}", response_model=TrackedLinkOut)
async def get_tracked_link(
    link_id: UUID, s: Read, request: Request, maker: Maker
) -> TrackedLinkOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await links.get(session, s.brand_id, link_id)
        clicks = await links.clicks(session, s.brand_id, [row.id])
        return _out(_settings(request), row, clicks.get(row.id, 0))


@router.post("/tracked-links/{link_id}/archive", response_model=TrackedLinkOut)
async def archive_tracked_link(
    link_id: UUID, s: Write, request: Request, maker: Maker
) -> TrackedLinkOut:
    """The link sends nobody on any more; again changes nothing."""
    async with tenant_session(s.ctx, maker) as session:
        row = await links.archive(session, s.ctx, s.brand_id, link_id, now=datetime.now(UTC))
        clicks = await links.clicks(session, s.brand_id, [row.id])
        return _out(_settings(request), row, clicks.get(row.id, 0))


@router.put("/tracked-links/{link_id}/bio", response_model=TrackedLinkOut)
async def set_tracked_link_bio(
    link_id: UUID, body: links.BioIn, s: Write, request: Request, maker: Maker
) -> TrackedLinkOut:
    """Show the link on the brand's link page, or take it off. 409 ``link_archived``,
    ``bio_full``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await links.set_bio(session, s.ctx, s.brand_id, link_id, body.on_bio)
        clicks = await links.clicks(session, s.brand_id, [row.id])
        return _out(_settings(request), row, clicks.get(row.id, 0))


@router.get("/link-page", response_model=BioPageOut)
async def get_link_page(s: Read, request: Request, maker: Maker) -> BioPageOut:
    """The brand's link page: its address and what it shows now."""
    settings = _settings(request)
    async with tenant_session(s.ctx, maker) as session:
        page = await links.bio(session, s.brand_id)
        if page is None:  # pragma: no cover - the scope found the brand
            raise not_found("brand")
        clicks = await links.clicks(session, s.brand_id, [r.id for r in page.links])
        return BioPageOut(
            url=_bio_url(settings, s.ctx.org_id, s.brand_id),
            links=[_out(settings, r, clicks.get(r.id, 0)) for r in page.links],
        )


# --- the public addresses -------------------------------------------------------------------


@public_router.post("/go/{token}", response_model=FollowOut)
async def follow_tracked_link(token: Token, request: Request, maker: Maker) -> FollowOut:
    """Counts one click and says where the link leads (the web app then sends the visitor
    there). 404 for a link that is not ours or is archived."""
    found = tokens.read(_settings(request).payment_link_token_key, token, tokens.GO_PURPOSE)
    if found is None:
        raise not_found("link")
    org_id, link_id = found
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        url = await links.follow(session, org_id, link_id, now=datetime.now(UTC))
    if url is None:
        raise not_found("link")
    return FollowOut(url=url)


@public_router.get("/links/{token}", response_model=PublicBioOut)
async def read_link_page(token: Token, request: Request, maker: Maker) -> PublicBioOut:
    """What a brand's link page shows. Changes nothing. 404 for a page that is not ours."""
    settings = _settings(request)
    found = tokens.read(settings.payment_link_token_key, token, tokens.BIO_PURPOSE)
    if found is None:
        raise not_found("link page")
    org_id, brand_id = found
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        page = await links.bio(session, brand_id)
    if page is None:
        raise not_found("link page")
    return PublicBioOut(
        brand=page.brand,
        links=[PublicBioLinkOut(name=r.name, go_url=_go_url(settings, r)) for r in page.links],
    )
