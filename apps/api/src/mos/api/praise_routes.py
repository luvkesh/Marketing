"""Praise Posts (backlog RM.2, ``mos.praise``): good reviews whose writers said yes, as post
pictures and on a public wall of love. Reading needs ``brand.read`` (as reviews do);
recording a yes, changing or withdrawing a quote and making a picture need
``creative.write``. The wall's public address shows allowed quotes from real reviews only and
nothing else about the writer."""

from datetime import UTC, datetime
from html import escape
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.api.knowledge_routes import AvScanner, Limits
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import not_found
from mos.core.storage import ObjectStore
from mos.creative import assets
from mos.creative.models import AssetVersion
from mos.paylinks import service as paylinks
from mos.paylinks import tokens
from mos.praise import pictures, service
from mos.praise.models import PraiseQuote
from mos.reputation.replies import CHANNEL_NAMES
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["praise"])
public_router = APIRouter(prefix="/api/v1/pay", tags=["praise"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Token = Annotated[
    str, Path(min_length=tokens.LENGTH, max_length=tokens.LENGTH, pattern=r"^[A-Za-z0-9_-]+$")
]
PICTURE_SECONDS = 3600


class PraiseQuoteOut(BaseModel):
    id: UUID
    review_id: UUID
    status: Literal["allowed", "withdrawn"]
    excerpt: str
    name_style: service.NameStyle
    shown_name: str | None = Field(description="How the writer is named; null for no name.")
    rating: int
    channel: str
    channel_name: str | None
    reviewed_at: datetime
    permission_how: service.PermissionHow
    permission_note: str
    recorded_by: UUID
    on_wall: bool
    style: service.Style
    version: int
    picture_asset_id: UUID | None
    picture_status: Literal["none", "checking", "ready", "failed"]
    picture_url: str | None = Field(description="A short-lived link (an hour) to the picture.")
    picture_drawable: bool = Field(
        description="Whether the picture font can draw the words and the name."
    )
    data_realm: Literal["live", "demo", "test"]
    created_at: datetime
    withdrawn_at: datetime | None


class PraiseCandidateOut(BaseModel):
    review_id: UUID
    rating: int
    author_name: str
    text: str
    channel: str
    channel_name: str | None
    reviewed_at: datetime
    data_realm: Literal["live", "demo", "test"]
    ask_words: str = Field(description="A reply that asks the writer's permission.")


class PraiseOut(BaseModel):
    quotes: list[PraiseQuoteOut]
    candidates: list[PraiseCandidateOut] = Field(
        description="4 and 5 star reviews with words and no quote yet, newest first."
    )
    wall_url: str = Field(description="The public wall of love.")
    embed_html: str = Field(description="Code to put the wall on the business's website.")
    on_wall: int = Field(description="Quotes the public wall shows now (real reviews only).")


class PublicPraiseQuoteOut(BaseModel):
    excerpt: str
    shown_name: str | None
    rating: int
    style: service.Style = Field(description="The look the business chose for it.")
    channel_name: str | None
    reviewed_at: datetime


class PublicPraiseWallOut(BaseModel):
    brand: str
    quotes: list[PublicPraiseQuoteOut]
    as_of: datetime


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _wall_url(settings: Settings, org_id: UUID, brand_id: UUID) -> str:
    token = tokens.token(settings.payment_link_token_key, org_id, brand_id, tokens.WALL_PURPOSE)
    return f"{settings.payment_page_base}/love/{token}"


def embed_html(url: str, brand: str) -> str:
    title = escape(f"What customers say about {brand}", quote=True)
    return (
        f'<iframe src="{escape(url, quote=True)}" title="{title}" loading="lazy" '
        'style="width:100%;min-height:640px;border:0"></iframe>'
    )


async def _pictures(
    session: AsyncSession, store: ObjectStore, brand_id: UUID, rows: list[PraiseQuote]
) -> dict[UUID, tuple[str, str | None]]:
    """Each picture's state and, once stored, a link: its newest version."""
    ids = [r.picture_asset_id for r in rows if r.picture_asset_id is not None]
    if not ids:
        return {}
    newest: dict[UUID, AssetVersion] = {}
    for version in await session.scalars(
        select(AssetVersion)
        .where(AssetVersion.brand_id == brand_id, AssetVersion.asset_id.in_(ids))
        .order_by(AssetVersion.version)
    ):
        newest[version.asset_id] = version
    out: dict[UUID, tuple[str, str | None]] = {}
    for asset_id, version in newest.items():
        if version.status == "stored" and version.detected_type is not None:
            url = await assets.download_url(session, store, brand_id, version.id, PICTURE_SECONDS)
            out[asset_id] = ("ready", url)
        elif version.status == "verifying":
            out[asset_id] = ("checking", None)
        else:
            out[asset_id] = ("failed", None)
    return out


def _out(row: PraiseQuote, brand: str, picture: tuple[str, str | None] | None) -> PraiseQuoteOut:
    status, url = picture or ("none", None)
    return PraiseQuoteOut(
        id=row.id,
        review_id=row.review_id,
        status=row.status,
        excerpt=row.excerpt,
        name_style=row.name_style,
        shown_name=row.shown_name,
        rating=row.rating,
        channel=row.channel,
        channel_name=CHANNEL_NAMES.get(row.channel),
        reviewed_at=row.reviewed_at,
        permission_how=row.permission_how,
        permission_note=row.permission_note,
        recorded_by=row.recorded_by,
        on_wall=row.on_wall,
        style=row.style,
        version=row.version,
        picture_asset_id=row.picture_asset_id,
        picture_status=status,
        picture_url=url,
        picture_drawable=not pictures.not_drawable("".join(pictures.texts(row, brand).values())),
        data_realm=row.data_realm,
        created_at=row.created_at,
        withdrawn_at=row.withdrawn_at,
    )


async def _brand(session: AsyncSession, brand_id: UUID) -> str:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand.name


async def _one(
    session: AsyncSession, store: ObjectStore, brand_id: UUID, row: PraiseQuote
) -> PraiseQuoteOut:
    brand = await _brand(session, brand_id)
    found = await _pictures(session, store, brand_id, [row])
    return _out(row, brand, found.get(row.picture_asset_id) if row.picture_asset_id else None)


@router.get("/praise", response_model=PraiseOut)
async def read_praise(s: Read, request: Request, maker: Maker, store: Store) -> PraiseOut:
    """The brand's quotes, the good reviews still to ask about, and the wall's address."""
    settings = _settings(request)
    async with tenant_session(s.ctx, maker) as session:
        brand = await _brand(session, s.brand_id)
        rows = list(await service.quotes(session, s.brand_id))
        found = await _pictures(session, store, s.brand_id, rows)
        reviews = await service.candidates(session, s.brand_id)
        shown = len(await service.wall(session, s.brand_id))
    url = _wall_url(settings, s.ctx.org_id, s.brand_id)
    return PraiseOut(
        quotes=[
            _out(r, brand, found.get(r.picture_asset_id) if r.picture_asset_id else None)
            for r in rows
        ],
        candidates=[
            PraiseCandidateOut(
                review_id=r.id,
                rating=r.rating,
                author_name=r.author_name,
                text=r.text,
                channel=r.channel,
                channel_name=CHANNEL_NAMES.get(r.channel),
                reviewed_at=r.reviewed_at,
                data_realm=r.data_realm,
                ask_words=service.ask_words(r.author_name, brand),
            )
            for r in reviews
        ],
        wall_url=url,
        embed_html=embed_html(url, brand),
        on_wall=shown,
    )


@router.post("/praise", response_model=PraiseQuoteOut, status_code=201)
async def allow_quote(
    body: service.PraiseQuoteIn, s: Write, maker: Maker, store: Store
) -> PraiseQuoteOut:
    """Records the writer's yes and makes the quote. 403 ``people_only``; 422 ``not_good``,
    ``not_their_words``, ``excerpt_length``; 409 ``already_made``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.create(session, s.ctx, s.brand_id, body)
        return await _one(session, store, s.brand_id, row)


@router.patch("/praise/{quote_id}", response_model=PraiseQuoteOut)
async def change_quote(
    quote_id: UUID, body: service.PraiseQuoteChange, s: Write, maker: Maker, store: Store
) -> PraiseQuoteOut:
    """Changes the words, the name, the picture style or whether it is on the wall. 409
    ``withdrawn``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.change(session, s.ctx, s.brand_id, quote_id, body)
        return await _one(session, store, s.brand_id, row)


@router.post("/praise/{quote_id}/withdraw", response_model=PraiseQuoteOut)
async def withdraw_quote(quote_id: UUID, s: Write, maker: Maker, store: Store) -> PraiseQuoteOut:
    """The writer changed their mind: off the wall at once, no new pictures."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.withdraw(session, s.ctx, s.brand_id, quote_id)
        return await _one(session, store, s.brand_id, row)


@router.post("/praise/{quote_id}/picture", response_model=PraiseQuoteOut)
async def make_picture(
    quote_id: UUID,
    s: Write,
    maker: Maker,
    store: Store,
    scanner: AvScanner,
    limits: Limits,
    background: BackgroundTasks,
) -> PraiseQuoteOut:
    """Draws the quote as a square post picture in the media library (``checking`` until
    the upload checks finish; the same quote and style give the same picture). 409
    ``withdrawn``; 422 ``picture_letters``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, quote_id)
        brand = await _brand(session, s.brand_id)
        made = await pictures.make(
            session, s.ctx, store, s.brand_id, brand, row, max_image_bytes=limits.max_bytes
        )
        out = await _one(session, store, s.brand_id, row)
    if not made.reused:
        background.add_task(
            assets.verify, maker, s.ctx, store, scanner, limits, s.brand_id, made.version.id
        )
    return out


@public_router.get("/love/{token}", response_model=PublicPraiseWallOut)
async def read_wall(token: Token, request: Request, maker: Maker) -> PublicPraiseWallOut:
    """What a brand's wall of love shows: quotes its writers allowed, from real reviews.
    Changes nothing. 404 for a wall that is not ours or whose organization is not active."""
    found = tokens.read(_settings(request).payment_link_token_key, token, tokens.WALL_PURPOSE)
    if found is None:
        raise not_found("wall")
    org_id, brand_id = found
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        if not await paylinks.serving(session, org_id):
            raise not_found("wall")
        brand = await session.get(Brand, brand_id)
        if brand is None or brand.status != "active":
            raise not_found("wall")
        rows = await service.wall(session, brand_id)
        return PublicPraiseWallOut(
            brand=brand.name,
            quotes=[
                PublicPraiseQuoteOut(
                    excerpt=r.excerpt,
                    shown_name=r.shown_name,
                    rating=r.rating,
                    style=r.style,
                    channel_name=CHANNEL_NAMES.get(r.channel),
                    reviewed_at=r.reviewed_at,
                )
                for r in rows
            ],
            as_of=datetime.now(UTC),
        )
