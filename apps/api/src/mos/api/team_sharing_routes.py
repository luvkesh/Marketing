"""Team Megaphone (``mos.advocacy``): the team shares approved posts from its own accounts.

Every member of the brand can read the posts offered, join or leave, take their own link
and count opening a share screen (``brand.read``): taking part is each person's own choice,
and only for themselves. Offering a post and closing an offer need ``planning.write``;
who brought in clicks needs ``analytics.read``. Nothing here posts anywhere: the person's
browser opens the platform's own share screen, and they post it, or not.
"""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.advocacy import service
from mos.api.deps import BrandScope, Maker, brand_scope
from mos.api.tracked_link_routes import CLICKS, go_address
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.iam.models import AppUser
from mos.paylinks import short

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["team sharing"])
Member = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
TAPS = (
    "Times this person opened a platform's share screen, their phone's share sheet or copied "
    "the words. Opening is not posting: we never learn whether they posted."
)


class MeOut(BaseModel):
    joined: bool
    joined_at: datetime | None
    left_at: datetime | None


class MyLinkOut(BaseModel):
    code: str = Field(description="Sent on as utm_content (utm_source is staff).")
    go_url: str = Field(description="The person's own address to share: it counts clicks.")


class PackOut(BaseModel):
    id: UUID
    adaptation_id: UUID
    title: str
    message: str = Field(description="Words suggested; each person may change them.")
    url: str = Field(description="The business's own page the links lead to.")
    channel: str = Field(description="The channel the approved post was made for.")
    format: str
    asset_version_ids: list[UUID] = Field(description="The post's pictures, in order.")
    post_url: str | None = Field(description="The business's own post, once it went out.")
    status: service.PackStatus
    data_realm: str
    created_by: UUID
    created_at: datetime
    closed_at: datetime | None
    my_link: MyLinkOut | None = Field(description="The asking person's own link, if taken.")
    my_clicks: int = Field(description=CLICKS)
    my_taps: int = Field(description=TAPS)
    team_clicks: int = Field(description=CLICKS)
    team_sharers: int = Field(description="People who took their own link for this post.")


class PackCountOut(BaseModel):
    count: int


class BoardRowOut(BaseModel):
    user_id: UUID
    name: str
    joined: bool = Field(description="False once the person left Team Megaphone.")
    links: int = Field(description="Posts this person took their own link for (all time).")
    taps: int = Field(description=TAPS)
    clicks: int = Field(description=CLICKS)


class BoardOut(BaseModel):
    since: date
    until: date
    classification: str = Field(
        default="measured", description="Counted by us when each address is opened."
    )
    total_clicks: int
    total_taps: int
    people: list[BoardRowOut]


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def _out(session: AsyncSession, settings: Settings, view: service.PackView) -> PackOut:
    p = view.pack
    my_link = None
    if view.my_link is not None:
        codes = await short.codes(session, "go", [view.my_link.id])
        my_link = MyLinkOut(
            code=view.my_link.code,
            go_url=go_address(settings, view.my_link, codes.get(view.my_link.id)),
        )
    return PackOut(
        id=p.id,
        adaptation_id=p.adaptation_id,
        title=p.title,
        message=p.message,
        url=p.url,
        channel=view.channel,
        format=view.format,
        asset_version_ids=view.asset_version_ids,
        post_url=view.post_url,
        status=p.status,
        data_realm=p.data_realm,
        created_by=p.created_by,
        created_at=p.created_at,
        closed_at=p.closed_at,
        my_link=my_link,
        my_clicks=view.my_clicks,
        my_taps=view.my_taps,
        team_clicks=view.team_clicks,
        team_sharers=view.team_sharers,
    )


@router.get("/team-sharing/me", response_model=MeOut)
async def get_my_team_sharing(s: Member, maker: Maker) -> MeOut:
    """Whether the asking person takes part (for the whole account, not one brand)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.membership(session, s.ctx)
    if row is None:
        return MeOut(joined=False, joined_at=None, left_at=None)
    return MeOut(joined=row.status == "joined", joined_at=row.joined_at, left_at=row.left_at)


@router.put("/team-sharing/me", response_model=MeOut)
async def set_my_team_sharing(body: service.JoinIn, s: Member, maker: Maker) -> MeOut:
    """Join or leave, only for oneself. Leaving keeps the links already shared working."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.set_joined(session, s.ctx, body.joined, now=datetime.now(UTC))
    if row is None:
        return MeOut(joined=False, joined_at=None, left_at=None)
    return MeOut(joined=row.status == "joined", joined_at=row.joined_at, left_at=row.left_at)


@router.post("/share-packs", response_model=PackOut, status_code=201)
async def create_share_pack(
    body: service.PackIn, s: Write, request: Request, maker: Maker
) -> PackOut:
    """Offer one approved post to the team. 404 unknown post; 409 ``not_approved``,
    ``already_offered``; 422 ``invalid_url``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.create_pack(session, s.ctx, s.brand_id, body)
        view = await service.pack_view(session, s.ctx, s.brand_id, row.id)
        return await _out(session, _settings(request), view)


@router.get("/share-packs", response_model=list[PackOut])
async def list_share_packs(
    s: Member,
    request: Request,
    maker: Maker,
    status: Annotated[service.PackStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[PackOut]:
    """Newest first, each with the asking person's own link and numbers."""
    settings = _settings(request)
    async with tenant_session(s.ctx, maker) as session:
        views = await service.packs(
            session, s.ctx, s.brand_id, status=status, limit=limit, offset=offset
        )
        return [await _out(session, settings, v) for v in views]


@router.get("/share-packs/count", response_model=PackCountOut)
async def count_share_packs(
    s: Member, maker: Maker, status: Annotated[service.PackStatus | None, Query()] = None
) -> PackCountOut:
    async with tenant_session(s.ctx, maker) as session:
        return PackCountOut(count=await service.counted(session, s.brand_id, status=status))


@router.get("/share-packs/{pack_id}", response_model=PackOut)
async def get_share_pack(pack_id: UUID, s: Member, request: Request, maker: Maker) -> PackOut:
    async with tenant_session(s.ctx, maker) as session:
        view = await service.pack_view(session, s.ctx, s.brand_id, pack_id)
        return await _out(session, _settings(request), view)


@router.post("/share-packs/{pack_id}/close", response_model=PackOut)
async def close_share_pack(pack_id: UUID, s: Write, request: Request, maker: Maker) -> PackOut:
    """No longer offered to the team; links already shared keep working."""
    async with tenant_session(s.ctx, maker) as session:
        await service.close_pack(session, s.ctx, s.brand_id, pack_id, now=datetime.now(UTC))
        view = await service.pack_view(session, s.ctx, s.brand_id, pack_id)
        return await _out(session, _settings(request), view)


@router.post("/share-packs/{pack_id}/my-link", response_model=PackOut)
async def take_my_share_link(pack_id: UUID, s: Member, request: Request, maker: Maker) -> PackOut:
    """The asking person's own link for this post, made the first time (the same after).
    409 ``not_joined``, ``pack_closed``."""
    async with tenant_session(s.ctx, maker) as session:
        person = await session.execute(
            select(AppUser.name, AppUser.email).where(AppUser.id == s.ctx.user_id)
        )
        name, email = person.one()
        label = (name or "").strip() or email.split("@", 1)[0]
        link = await service.my_link(session, s.ctx, s.brand_id, pack_id, name=label)
        await short.ensure(session, s.ctx, s.brand_id, "go", link.id)
        view = await service.pack_view(session, s.ctx, s.brand_id, pack_id)
        return await _out(session, _settings(request), view)


@router.post("/share-packs/{pack_id}/taps", status_code=204)
async def count_share_tap(pack_id: UUID, body: service.TapIn, s: Member, maker: Maker) -> Response:
    """Counts the asking person opening a share screen (or copying the words) for this post.
    409 ``not_joined``, ``pack_closed``."""
    async with tenant_session(s.ctx, maker) as session:
        await service.tap(session, s.ctx, s.brand_id, pack_id, body.channel, now=datetime.now(UTC))
    return Response(status_code=204)


@router.get("/team-sharing/board", response_model=BoardOut)
async def team_sharing_board(
    s: Read,
    maker: Maker,
    days: Annotated[int, Query(ge=1, le=service.MAX_BOARD_DAYS)] = 30,
) -> BoardOut:
    """Who brought in clicks in the last ``days`` days (UTC, today included), most first.
    Only people who took a link are listed: not taking part is never shown."""
    async with tenant_session(s.ctx, maker) as session:
        b = await service.board(
            session, s.ctx, s.brand_id, today=datetime.now(UTC).date(), days=days
        )
    return BoardOut(
        since=b.since,
        until=b.until,
        total_clicks=b.total_clicks,
        total_taps=b.total_taps,
        people=[
            BoardRowOut(
                user_id=r.user_id,
                name=r.name,
                joined=r.joined,
                links=r.links,
                taps=r.taps,
                clicks=r.clicks,
            )
            for r in b.rows
        ],
    )
