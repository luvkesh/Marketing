"""Lucky Draw (``mos.giveaways``): a brand's giveaways, the draw, and the public record.

Reading needs ``analytics.read``; opening, calling off, drawing and deciding winners
``planning.write``. The public record has no sign-in: a signed token names the giveaway and
grants nothing but reading its rules and, after the draw, its result. The secret behind the
draw is never answered before the draw.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import not_found
from mos.giveaways import draw, service
from mos.giveaways.models import Giveaway
from mos.paylinks import service as paylinks
from mos.paylinks import tokens
from mos.tenancy.models import Brand, Organization

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["giveaways"])
public_router = APIRouter(prefix="/api/v1/pay/draw", tags=["giveaways"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Token = Annotated[
    str, Path(min_length=tokens.LENGTH, max_length=tokens.LENGTH, pattern=r"^[A-Za-z0-9_-]+$")
]


class GiveawayPostOut(BaseModel):
    id: UUID
    channel: str
    url: str | None
    published_at: datetime | None
    caption: str = Field(description="The start of the post's words.")
    picture_version_id: UUID | None = Field(
        description="The post's first picture (an asset version), if it has one."
    )


class GiveawayEntryOut(BaseModel):
    position: int
    name: str = Field(description="Shortened, as on the public record.")
    entry_hash: str
    commented_at: datetime


class GiveawayPickOut(BaseModel):
    id: UUID
    round: int
    position: int
    name: str = Field(description="The winner's name as their comment shows it.")
    author_ref: str
    comment_id: UUID | None
    status: Literal["picked", "confirmed", "set_aside"]
    set_aside_reason: str | None
    decided_at: datetime | None


class GiveawayOut(BaseModel):
    id: UUID
    title: str
    prize: str
    prize_value_minor: int | None
    currency: str
    winners: int
    publication_id: UUID
    channel: str
    post_url: str | None
    picture_version_id: UUID | None = Field(
        description="The post's first picture (an asset version), if it has one."
    )
    opens_at: datetime
    closes_at: datetime
    timezone: str
    keyword: str | None
    min_mentions: int
    excluded: list[str]
    min_age: int
    residency: str
    claim_days: int
    tax_paid_by: Literal["brand", "winner"]
    rules_text: str
    seed_hash: str
    status: Literal["open", "drawn", "cancelled"]
    record_url: str = Field(description="The public record: rules now, the result after the draw.")
    entries: int = Field(description="Entries counted at the draw; 0 before it.")
    picks: list[GiveawayPickOut]
    comments_read_at: datetime | None = Field(
        description="When the post's comments were last read; the draw needs a read after close."
    )
    drawn_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    data_realm: str
    created_at: datetime


class CancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class PickDecisionIn(BaseModel):
    confirm: bool = Field(description="true: the winner is confirmed; false: set aside.")
    reason: str | None = Field(default=None, max_length=300)


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _record_url(settings: Settings, row: Giveaway) -> str:
    token = tokens.token(
        settings.payment_link_token_key, row.organization_id, row.id, tokens.DRAW_PURPOSE
    )
    return f"{settings.payment_page_base}/draw/{token}"


async def _out(session: AsyncSession, settings: Settings, g: Giveaway) -> GiveawayOut:
    entries = await service.entries(session, g)
    by_id = {e.id: e for e in entries}
    picks = await service.picks(session, g)
    return GiveawayOut(
        id=g.id,
        title=g.title,
        prize=g.prize,
        prize_value_minor=g.prize_value_minor,
        currency=g.currency,
        winners=g.winners,
        publication_id=g.publication_id,
        channel=g.channel,
        post_url=g.post_url,
        picture_version_id=(await service.pictures(session, [g.publication_id])).get(
            g.publication_id
        ),
        opens_at=g.opens_at,
        closes_at=g.closes_at,
        timezone=g.timezone,
        keyword=g.keyword,
        min_mentions=g.min_mentions,
        excluded=g.excluded,
        min_age=g.min_age,
        residency=g.residency,
        claim_days=g.claim_days,
        tax_paid_by=g.tax_paid_by,
        rules_text=g.rules_text,
        seed_hash=g.seed_hash,
        status=g.status,
        record_url=_record_url(settings, g),
        entries=len(entries),
        picks=[
            GiveawayPickOut(
                id=p.id,
                round=p.round,
                position=by_id[p.entry_id].position,
                name=by_id[p.entry_id].author_name,
                author_ref=by_id[p.entry_id].author_ref,
                comment_id=by_id[p.entry_id].comment_id,
                status=p.status,
                set_aside_reason=p.set_aside_reason,
                decided_at=p.decided_at,
            )
            for p in picks
        ],
        comments_read_at=await service.comments_read_at(session, g.integration_account_id),
        drawn_at=g.drawn_at,
        cancelled_at=g.cancelled_at,
        cancel_reason=g.cancel_reason,
        data_realm=g.data_realm,
        created_at=g.created_at,
    )


def _caption(copy: object) -> str:
    """The start of a post's words: its copy is the adaptation's fields ({"text": ...})."""
    if isinstance(copy, dict):
        words = next(
            (copy[k] for k in ("text", "caption", "body") if isinstance(copy.get(k), str)),
            next((v for v in copy.values() if isinstance(v, str)), ""),
        )
    else:
        words = copy if isinstance(copy, str) else ""
    return " ".join(words.split())[:140]


@router.get("/giveaway-posts", response_model=list[GiveawayPostOut])
async def list_giveaway_posts(s: Read, maker: Maker) -> list[GiveawayPostOut]:
    """The brand's published Instagram and Facebook posts a giveaway can run on."""
    async with tenant_session(s.ctx, maker) as session:
        posts = await service.posts(session, s.brand_id)
        pictures = await service.pictures(session, [p.id for p in posts])
        return [
            GiveawayPostOut(
                id=p.id,
                channel=p.channel,
                url=p.url,
                published_at=p.published_at,
                caption=_caption(p.content.get("copy")),
                picture_version_id=pictures.get(p.id),
            )
            for p in posts
        ]


@router.get("/giveaways", response_model=list[GiveawayOut])
async def list_giveaways(s: Read, request: Request, maker: Maker) -> list[GiveawayOut]:
    settings = _settings(request)
    async with tenant_session(s.ctx, maker) as session:
        return [await _out(session, settings, g) for g in await service.listed(session, s.brand_id)]


@router.post("/giveaways", response_model=GiveawayOut, status_code=201)
async def open_giveaway(
    body: service.GiveawayIn, s: Write, request: Request, maker: Maker
) -> GiveawayOut:
    """Opens a giveaway on a published post. Its rules and the fingerprint of the draw's
    secret are fixed from now on. 422 ``unknown_post``, ``mentions_not_allowed`` (Facebook)."""
    settings = _settings(request)
    async with tenant_session(s.ctx, maker) as session:
        org = await session.get(Organization, s.ctx.org_id)
        if org is None:
            raise not_found("organization")
        row = await service.create(
            session,
            s.ctx,
            s.brand_id,
            body,
            realm=org.data_realm,
            record_url=lambda g: _record_url(settings, g),
        )
        return await _out(session, settings, row)


@router.get("/giveaways/{giveaway_id}", response_model=GiveawayOut)
async def read_giveaway(giveaway_id: UUID, s: Read, request: Request, maker: Maker) -> GiveawayOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, giveaway_id)
        return await _out(session, _settings(request), row)


@router.post("/giveaways/{giveaway_id}/cancel", response_model=GiveawayOut)
async def cancel_giveaway(
    giveaway_id: UUID, body: CancelIn, s: Write, request: Request, maker: Maker
) -> GiveawayOut:
    """Calls it off before the draw, with the reason (shown on the public record)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.cancel(session, s.ctx, s.brand_id, giveaway_id, body.reason)
        return await _out(session, _settings(request), row)


@router.post("/giveaways/{giveaway_id}/draw", response_model=GiveawayOut)
async def draw_giveaway(giveaway_id: UUID, s: Write, request: Request, maker: Maker) -> GiveawayOut:
    """Freezes the entries, reveals the secret and picks the winners, once. 409
    ``entries_still_open``, ``comments_not_read`` (read the post's comments after close)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.run_draw(session, s.ctx, s.brand_id, giveaway_id)
        return await _out(session, _settings(request), row)


@router.post("/giveaways/{giveaway_id}/picks/{pick_id}", response_model=GiveawayOut)
async def decide_giveaway_pick(
    giveaway_id: UUID,
    pick_id: UUID,
    body: PickDecisionIn,
    s: Write,
    request: Request,
    maker: Maker,
) -> GiveawayOut:
    """Confirms a winner, or sets one aside with the reason, which draws the next one."""
    async with tenant_session(s.ctx, maker) as session:
        await service.decide_pick(
            session,
            s.ctx,
            s.brand_id,
            giveaway_id,
            pick_id,
            confirm=body.confirm,
            reason=body.reason,
        )
        row = await service.get(session, s.brand_id, giveaway_id)
        return await _out(session, _settings(request), row)


# --- the public record ----------------------------------------------------------------------


class PublicPickOut(BaseModel):
    round: int
    position: int
    name: str = Field(description="In full for a winner; shortened once set aside.")
    status: Literal["picked", "confirmed", "set_aside"]
    set_aside_reason: str | None


class PublicDrawOut(BaseModel):
    brand: str
    title: str
    prize: str
    channel: str
    post_url: str | None
    opens_at: datetime
    closes_at: datetime
    rules_text: str
    status: Literal["open", "drawn", "cancelled"]
    cancel_reason: str | None
    seed_hash: str
    seed: str | None = Field(description="Revealed at the draw; null before it.")
    entries_hash: str | None
    entries: list[GiveawayEntryOut]
    picks: list[PublicPickOut]
    drawn_at: datetime | None


@public_router.get("/{token}", response_model=PublicDrawOut)
async def read_draw_record(token: Token, request: Request, maker: Maker) -> PublicDrawOut:
    """A giveaway's public record. Changes nothing. 404 for one that is not ours or of an
    organization that is not active."""
    found = tokens.read(_settings(request).payment_link_token_key, token, tokens.DRAW_PURPOSE)
    if found is None:
        raise not_found("giveaway")
    org_id, giveaway_id = found
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        g = await session.get(Giveaway, giveaway_id)
        if g is None or not await paylinks.serving(session, org_id):
            raise not_found("giveaway")
        brand = await session.get(Brand, g.brand_id)
        entries = await service.entries(session, g)
        by_id = {e.id: e for e in entries}
        drawn = g.status == "drawn"
        return PublicDrawOut(
            brand=brand.name if brand else "",
            title=g.title,
            prize=g.prize,
            channel=g.channel,
            post_url=g.post_url,
            opens_at=g.opens_at,
            closes_at=g.closes_at,
            rules_text=g.rules_text,
            status=g.status,
            cancel_reason=g.cancel_reason,
            seed_hash=g.seed_hash,
            seed=g.seed if drawn else None,
            entries_hash=g.entries_hash,
            entries=[
                GiveawayEntryOut(
                    position=e.position,
                    name=draw.masked(e.author_name),
                    entry_hash=e.entry_hash,
                    commented_at=e.commented_at,
                )
                for e in entries
            ],
            picks=[
                PublicPickOut(
                    round=p.round,
                    position=by_id[p.entry_id].position,
                    name=by_id[p.entry_id].author_name
                    if p.status != "set_aside"
                    else draw.masked(by_id[p.entry_id].author_name),
                    status=p.status,
                    set_aside_reason=p.set_aside_reason,
                )
                for p in await service.picks(session, g)
            ],
            drawn_at=g.drawn_at,
        )
