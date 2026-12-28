"""Tracked links and the brand's link page (backlog P.1.5, ``mos.paylinks.links``).

Reading needs ``analytics.read``; making, archiving and choosing what the link page shows
``planning.write``. The public addresses have no sign-in: a signed token names the link or
the brand and grants nothing but being sent on (counted) or reading the link page.
"""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.api.http_security import public_key, within_request_limit
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.paylinks import links, service, short, tokens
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
    calendar_entry_id: UUID | None = Field(description="The planned post it was made for.")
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


async def public_limit(request: Request, kind: str, target: str) -> bool:
    """Whether one more request of a public address fits the request limit
    (``MOS_API_RATE_LIMIT_*``, per link rather than per person: visitors have no account).
    Over it, a click still leads on but is not counted, so a loop cannot inflate the counts
    (bug t2-9)."""
    settings = _settings(request)
    return await within_request_limit(
        request.app.state.rate_limiter,
        public_key(kind, target),
        per_minute=settings.api_rate_limit_per_minute,
        burst=settings.api_rate_limit_burst,
    )


def go_address(settings: Settings, row: TrackedLink, code: str | None = None) -> str:
    """The address to share for a tracked link: its short one when it has a code."""
    if code is not None:
        return f"{settings.short_link_base}/{code}"
    token = tokens.token(
        settings.payment_link_token_key, row.organization_id, row.id, tokens.GO_PURPOSE
    )
    return f"{settings.payment_page_base}/go/{token}"


def _bio_url(settings: Settings, org_id: UUID, brand_id: UUID, code: str | None = None) -> str:
    if code is not None:
        return f"{settings.short_link_base}/{code}"
    token = tokens.token(settings.payment_link_token_key, org_id, brand_id, tokens.BIO_PURPOSE)
    return f"{settings.payment_page_base}/links/{token}"


def _out(
    settings: Settings, row: TrackedLink, clicks: int, code: str | None = None
) -> TrackedLinkOut:
    return TrackedLinkOut(
        id=row.id,
        code=row.code,
        name=row.name,
        placement=row.placement,
        url=row.url,
        destination=links.tagged(row),
        go_url=go_address(settings, row, code),
        campaign_id=row.campaign_id,
        calendar_entry_id=row.calendar_entry_id,
        on_bio=row.on_bio,
        status=row.status,
        clicks=clicks,
        created_by=row.created_by,
        created_at=row.created_at,
        archived_at=row.archived_at,
    )


async def _many(
    session: Any, settings: Settings, brand_id: UUID, rows: list[TrackedLink]
) -> list[TrackedLinkOut]:
    ids = [r.id for r in rows]
    clicks = await links.clicks(session, brand_id, ids)
    codes = await short.codes(session, "go", ids)
    return [_out(settings, r, clicks.get(r.id, 0), codes.get(r.id)) for r in rows]


@router.post("/tracked-links", response_model=TrackedLinkOut, status_code=201)
async def create_tracked_link(
    body: links.LinkIn, s: Write, request: Request, maker: Maker
) -> TrackedLinkOut:
    """Make a link. 422 ``invalid_url`` (HTTPS only), ``unknown_campaign``,
    ``unknown_calendar_entry``; 409
    ``bio_full``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await links.create(session, s.ctx, s.brand_id, body)
        code = await short.ensure(session, s.ctx, s.brand_id, "go", row.id)
        return _out(_settings(request), row, 0, code)


@router.get("/tracked-links", response_model=list[TrackedLinkOut])
async def list_tracked_links(
    s: Read,
    request: Request,
    maker: Maker,
    status: Annotated[service.Status | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TrackedLinkOut]:
    """Newest first; ``/tracked-links/count`` says how many there are."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await links.listed(session, s.brand_id, status=status, limit=limit, offset=offset)
        return await _many(session, _settings(request), s.brand_id, rows)


class TrackedLinkCountOut(BaseModel):
    count: int


@router.get("/tracked-links/count", response_model=TrackedLinkCountOut)
async def count_tracked_links(
    s: Read, maker: Maker, status: Annotated[service.Status | None, Query()] = None
) -> TrackedLinkCountOut:
    """How many links the list pages through, with the same filter."""
    async with tenant_session(s.ctx, maker) as session:
        return TrackedLinkCountOut(count=await links.counted(session, s.brand_id, status=status))


@router.get("/tracked-links/{link_id}", response_model=TrackedLinkOut)
async def get_tracked_link(
    link_id: UUID, s: Read, request: Request, maker: Maker
) -> TrackedLinkOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await links.get(session, s.brand_id, link_id)
        return (await _many(session, _settings(request), s.brand_id, [row]))[0]


@router.post("/tracked-links/{link_id}/archive", response_model=TrackedLinkOut)
async def archive_tracked_link(
    link_id: UUID, s: Write, request: Request, maker: Maker
) -> TrackedLinkOut:
    """The link sends nobody on any more; again changes nothing."""
    async with tenant_session(s.ctx, maker) as session:
        row = await links.archive(session, s.ctx, s.brand_id, link_id, now=datetime.now(UTC))
        return (await _many(session, _settings(request), s.brand_id, [row]))[0]


@router.put("/tracked-links/{link_id}/bio", response_model=TrackedLinkOut)
async def set_tracked_link_bio(
    link_id: UUID, body: links.BioIn, s: Write, request: Request, maker: Maker
) -> TrackedLinkOut:
    """Show the link on the brand's link page, or take it off. 409 ``link_archived``,
    ``bio_full``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await links.set_bio(session, s.ctx, s.brand_id, link_id, body.on_bio)
        return (await _many(session, _settings(request), s.brand_id, [row]))[0]


@router.get("/link-page", response_model=BioPageOut)
async def get_link_page(s: Read, request: Request, maker: Maker) -> BioPageOut:
    """The brand's link page: its address and what it shows now. The page's short address
    is made the first time this is read, so it is the same from then on."""
    settings = _settings(request)
    async with tenant_session(s.ctx, maker) as session:
        page = await links.bio(session, s.brand_id)
        if page is None:  # pragma: no cover - the scope found the brand
            raise not_found("brand")
        code = await short.ensure(session, s.ctx, s.brand_id, "bio", s.brand_id)
        return BioPageOut(
            url=_bio_url(settings, s.ctx.org_id, s.brand_id, code),
            links=await _many(session, settings, s.brand_id, page.links),
        )


# --- the public addresses -------------------------------------------------------------------

CountClick = Annotated[
    bool,
    Query(description="false: a HEAD request or a link-preview bot opened it; count nothing."),
]


@public_router.post("/go/{token}", response_model=FollowOut)
async def follow_tracked_link(
    token: Token, request: Request, maker: Maker, count: CountClick = True
) -> FollowOut:
    """Counts one click and says where the link leads (the web app then sends the visitor
    there). ``count=false`` for a request that is not a person's click (a HEAD request, a
    link-preview bot): nothing is counted. 404 for a link that is not ours or is archived,
    or whose organization is not active (suspended or being deleted)."""
    found = tokens.read(_settings(request).payment_link_token_key, token, tokens.GO_PURPOSE)
    if found is None:
        raise not_found("link")
    org_id, link_id = found
    count = count and await public_limit(request, "go", str(link_id))
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        url = None
        if await service.serving(session, org_id):
            url = await links.follow(session, org_id, link_id, now=datetime.now(UTC), count=count)
    if url is None:
        raise not_found("link")
    return FollowOut(url=url)


@public_router.get("/links/{token}", response_model=PublicBioOut)
async def read_link_page(token: Token, request: Request, maker: Maker) -> PublicBioOut:
    """What a brand's link page shows. Changes nothing. 404 for a page that is not ours
    or whose organization is not active."""
    settings = _settings(request)
    found = tokens.read(settings.payment_link_token_key, token, tokens.BIO_PURPOSE)
    if found is None:
        raise not_found("link page")
    org_id, brand_id = found
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        page = (
            await links.bio(session, brand_id) if await service.serving(session, org_id) else None
        )
        if page is None:
            raise not_found("link page")
        codes = await short.codes(session, "go", [r.id for r in page.links])
    return PublicBioOut(
        brand=page.brand,
        links=[
            PublicBioLinkOut(name=r.name, go_url=go_address(settings, r, codes.get(r.id)))
            for r in page.links
        ],
    )


class ShortOut(BaseModel):
    kind: Literal["go", "bio", "pay"]
    url: str | None = Field(
        description="go: where the visitor is sent (the click is counted). Else null."
    )
    token: str | None = Field(
        description="bio and pay: the token of the long address of the same page. Else null."
    )


@public_router.post("/short/{code}", response_model=ShortOut)
async def follow_short_address(
    code: Annotated[str, Path(min_length=8, max_length=8, pattern=r"^[A-Za-z0-9]+$")],
    request: Request,
    maker: Maker,
    count: CountClick = True,
) -> ShortOut:
    """What a short address (``<site>/l/<code>``) stands for. A tracked link counts one
    click (unless ``count=false``: not a person's click) and gives the address to send the
    visitor to; a link page or a payment link's page gives the token of its long address.
    Capital and small letters are the same. 404 for a code that is not ours, a tracked
    link that is archived, or an organization that is not active."""
    found = await short.find(maker, code.upper())
    if found is None:
        # Guessing codes: unknown codes share one bucket, so trying many in a row is
        # refused while every real code keeps working.
        if not await public_limit(request, "short-unknown", "all"):
            raise ProblemError(429, "rate_limited", "too many unknown addresses; try later")
        raise not_found("address")
    key = _settings(request).payment_link_token_key
    if found.kind == "go":
        count = count and await public_limit(request, "go", str(found.target_id))
    async with tenant_session(OrgContext(found.org_id, "system", None), maker) as session:
        if not await service.serving(session, found.org_id):
            raise not_found("address")
        url = None
        if found.kind == "go":
            url = await links.follow(
                session, found.org_id, found.target_id, now=datetime.now(UTC), count=count
            )
    if found.kind == "go":
        if url is None:
            raise not_found("address")
        return ShortOut(kind="go", url=url, token=None)
    purpose = tokens.BIO_PURPOSE if found.kind == "bio" else tokens.PURPOSE
    token = tokens.token(key, found.org_id, found.target_id, purpose)
    return ShortOut(kind=found.kind, url=None, token=token)
