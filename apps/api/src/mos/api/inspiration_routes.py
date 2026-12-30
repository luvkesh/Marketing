"""The AI-first Studio (owner ask, 2026-12-21): inspirations people add or pick from what
the app caught (``mos.creative.inspirations``), posts the AI team makes step after step
(``mos.creative.auto_posts``) and the AI tools the Studio works with
(``mos.creative.ai_tools``). Reading needs ``brand.read``; adding, removing and asking
need ``creative.write``. Nothing here publishes."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.api.stock_routes import Libraries
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.errors import ProblemError, not_found
from mos.creative import ai_tools, auto_posts, bulk_approval, claims, inspirations
from mos.creative.models import INSPIRATION_KINDS, INSPIRATION_SOURCES, Inspiration
from mos.creative.photo_posts import STAGES
from mos.planning.calendar import local_of
from mos.research import trend_scouts
from mos.research.models import TrendScout
from mos.seasons import service as seasons
from mos.tenancy.models import Brand, Organization

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["creative"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Kind = Literal[INSPIRATION_KINDS]  # type: ignore[valid-type]
Source = Literal[INSPIRATION_SOURCES]  # type: ignore[valid-type]
Stage = Literal[STAGES]  # type: ignore[valid-type]


class InspirationIn(BaseModel):
    kind: Kind
    source: Source
    title: str = Field(min_length=1, max_length=inspirations.MAX_TITLE)
    note: str | None = Field(
        default=None, max_length=inspirations.MAX_NOTE, description="What to take from it."
    )
    url: str | None = Field(default=None, max_length=inspirations.MAX_URL)
    asset_id: UUID | None = Field(
        default=None, description="A picture uploaded to the media library (kind picture)."
    )
    caught_ref: str | None = Field(
        default=None,
        max_length=80,
        description="What the app caught, as listed by GET inspirations/caught.",
    )


class InspirationOut(BaseModel):
    id: UUID
    kind: Kind
    source: Source
    source_label: str
    title: str
    note: str | None
    url: str | None
    asset_id: UUID | None
    caught_ref: str | None
    status: str
    created_by: UUID
    created_at: datetime
    data_realm: str


def inspiration_out(row: Inspiration) -> InspirationOut:
    return InspirationOut(
        id=row.id,
        kind=row.kind,
        source=row.source,
        source_label=inspirations.SOURCE_LABEL.get(row.source, "An idea"),
        title=row.title,
        note=row.note,
        url=row.url,
        asset_id=row.asset_id,
        caught_ref=row.caught_ref,
        status=row.status,
        created_by=row.created_by,
        created_at=row.created_at,
        data_realm=row.data_realm,
    )


class CaughtOut(BaseModel):
    ref: str
    kind: Literal["trend", "season", "competitor", "scout"]
    title: str
    detail: str
    day: date = Field(description="When it was seen, or when the festival or season starts.")
    # Only for "scout": the AI team named it from what it knows, with no source, so it is
    # an estimate for a person to check, with how sure it was of the date.
    classification: Literal["measured", "estimated"] = "measured"
    sure: Literal["high", "medium", "low"] | None = None
    where: str | None = Field(default=None, description='"world" or a two-letter country.')
    post_idea: str | None = None


class TrendScoutOut(BaseModel):
    id: UUID
    status: Literal["requested", "scouting", "found", "failed"]
    summary: str | None
    knowledge_note: str | None
    items: int
    reason: str | None
    created_at: datetime
    finished_at: datetime | None


class ScoutState(BaseModel):
    """Whether the scout can be asked, and its latest run."""

    ready: bool
    latest: TrendScoutOut | None


def scout_out(row: TrendScout) -> TrendScoutOut:
    return TrendScoutOut(
        id=row.id,
        status=row.status,
        summary=row.summary,
        knowledge_note=row.knowledge_note,
        items=len(row.items),
        reason=row.reason,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


def scouted(row: TrendScout, today: date) -> list[CaughtOut]:
    """The latest run's items that are not over, soonest first (going-on trends today)."""
    out: list[CaughtOut] = []
    for i in row.items:
        starts = date.fromisoformat(i["starts_on"]) if i.get("starts_on") else None
        ends = date.fromisoformat(i["ends_on"]) if i.get("ends_on") else starts
        if ends is not None and ends < today:
            continue
        out.append(
            CaughtOut(
                ref=f"scout:{i['id']}",
                kind="scout",
                title=i["title"],
                detail=i["why"],
                day=starts or today,
                classification="estimated",
                sure=i["sure"],
                where=i["where"],
                post_idea=i["post_idea"],
            )
        )
    return sorted(out, key=lambda c: c.day)


class AutoPostIn(BaseModel):
    calendar_entry_id: UUID
    inspiration_ids: list[UUID] = Field(default_factory=list, max_length=5)
    say: str | None = Field(
        default=None,
        max_length=auto_posts.MAX_SAY,
        description="What the owner wants said (an offer, an occasion), if anything.",
    )
    ahead: bool = Field(
        default=False,
        description="Write it to the end before anyone is asked: each next version is "
        "written while the one before waits for its yes, and the AI picks the pictures. "
        "Every version is still checked and approved by a person, in order.",
    )


class AutoPostOut(BaseModel):
    id: UUID
    calendar_entry_id: UUID
    topic: str | None
    channel: str | None
    format: str | None
    planned_local: datetime | None
    started_by: UUID
    started_at: datetime
    stage: Stage
    next_step: str | None = Field(description="What going on does now; null while it waits.")
    waiting: str | None = Field(description="What it waits for, in words.")
    brief_id: UUID | None
    brief_status: str | None
    master_content_id: UUID | None
    master_status: str | None
    headline: str | None = Field(description="The AI's main version, once written.")
    adaptation_id: UUID | None
    adaptation_status: str | None
    picture_ids: list[UUID] = Field(
        description="The pictures or videos the channel post shows (asset versions)."
    )
    needs_picture: bool = Field(
        description="The format shows pictures or video: going on to the post needs them."
    )
    checks_failed: bool = Field(
        default=False,
        description="The version waiting for approval did not pass its checks, so it "
        "cannot be approved until it is changed.",
    )
    inspirations: list[InspirationOut]
    ahead: bool = Field(default=False, description="Written ahead (see AutoPostIn.ahead).")
    data_realm: str


def auto_post_out(p: auto_posts.Progress) -> AutoPostOut:
    def of(row: Any, name: str) -> Any:
        return getattr(row, name) if row is not None else None

    s = p.stage
    return AutoPostOut(
        id=p.row.id,
        calendar_entry_id=p.row.calendar_entry_id,
        topic=of(s.entry, "topic"),
        channel=of(s.entry, "channel"),
        format=of(s.entry, "format"),
        planned_local=None if s.entry is None else local_of(s.entry),
        started_by=p.row.started_by,
        started_at=p.row.created_at,
        stage=s.stage,
        next_step=p.next_step,
        waiting=p.waiting,
        brief_id=of(s.brief, "id"),
        brief_status=of(s.brief, "status"),
        master_content_id=of(s.master, "id"),
        master_status=of(s.master, "status"),
        headline=of(s.master, "headline"),
        adaptation_id=of(s.post, "id"),
        adaptation_status=of(s.post, "status"),
        picture_ids=list(s.post.asset_version_ids) if s.post is not None else [],
        needs_picture=p.needs_picture,
        checks_failed=p.checks_failed,
        inspirations=[inspiration_out(i) for i in p.inspirations],
        ahead=p.row.ahead,
        data_realm=p.row.data_realm,
    )


class AiToolOut(BaseModel):
    key: str
    kind: Literal["writing", "pictures", "video", "stock"]
    name: str
    maker: str
    does: str
    state: Literal["on", "practice", "off"] = Field(
        description="on: answers real work; practice: a stand-in answers; off: not set up."
    )


@router.get("/inspirations", response_model=list[InspirationOut])
async def list_inspirations(s: Read, maker: Maker) -> list[InspirationOut]:
    """The brand's inspirations, newest first."""
    async with tenant_session(s.ctx, maker) as session:
        return [inspiration_out(r) for r in await inspirations.listed(session, s.brand_id)]


@router.post("/inspirations", response_model=InspirationOut, status_code=201)
async def add_inspiration(body: InspirationIn, s: Write, maker: Maker) -> InspirationOut:
    """A link, a note or an uploaded picture to take after; picking a caught item twice
    returns the one kept."""
    async with tenant_session(s.ctx, maker) as session:
        org = await session.get(Organization, s.ctx.org_id)
        if org is None or await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        row = await inspirations.create(
            session,
            s.ctx,
            s.brand_id,
            inspirations.NewInspiration(
                kind=body.kind,
                source=body.source,
                title=body.title,
                note=body.note,
                url=body.url,
                asset_id=body.asset_id,
                caught_ref=body.caught_ref,
            ),
            realm=org.data_realm,
        )
        return inspiration_out(row)


@router.get("/inspirations/caught", response_model=list[CaughtOut])
async def list_caught(s: Read, maker: Maker) -> list[CaughtOut]:
    """What the app caught by itself: big events and viral trends the AI team named (its
    suggestions, to check), festivals and seasons ahead, rising search terms and competitor
    changes that are still new."""
    async with tenant_session(s.ctx, maker) as session:
        today = await claims.today(session, s.brand_id)
        scout = await trend_scouts.latest_found(session, s.brand_id)
        spotted = scouted(scout, today) if scout is not None else []
        ahead = [
            CaughtOut(
                ref=f"season:{u.event.id}",
                kind="season",
                title=u.event.name,
                detail=u.event.note or f"Starts {u.event.starts_on:%d %b}.",
                day=u.event.starts_on,
            )
            for u in (await seasons.upcoming(session, s.brand_id, today))[: inspirations.MAX_CAUGHT]
        ]
        found = [
            CaughtOut(ref=c.ref, kind=c.kind, title=c.title, detail=c.detail, day=c.day)
            for c in await inspirations.caught(session, s.brand_id, today)
        ]
        return spotted + ahead + found


@router.get("/trend-scouts/latest", response_model=ScoutState)
async def latest_trend_scout(s: Read, maker: Maker) -> ScoutState:
    async with tenant_session(s.ctx, maker) as session:
        row = await trend_scouts.latest(session, s.brand_id)
        return ScoutState(
            ready=trend_scouts.scout_active(), latest=scout_out(row) if row is not None else None
        )


@router.post("/trend-scouts", response_model=TrendScoutOut, status_code=202)
async def ask_trend_scout(s: Write, maker: Maker) -> TrendScoutOut:
    """Asks the AI team for the big events and viral trends ahead (launches, award nights,
    big films, sporting events, viral formats) for the world and the brand's countries. It
    names them from what it knows, with no source; they show in caught when it is done."""
    async with tenant_session(s.ctx, maker) as session:
        org = await session.get(Organization, s.ctx.org_id)
        if org is None or await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        row = await trend_scouts.request(session, s.ctx, s.brand_id, realm=org.data_realm)
        return scout_out(row)


@router.delete("/inspirations/{inspiration_id}", response_model=InspirationOut)
async def remove_inspiration(inspiration_id: UUID, s: Write, maker: Maker) -> InspirationOut:
    """Takes it off the list; briefs that name it keep it."""
    async with tenant_session(s.ctx, maker) as session:
        return inspiration_out(
            await inspirations.remove(session, s.ctx, s.brand_id, inspiration_id)
        )


@router.post("/auto-posts", response_model=AutoPostOut, status_code=201)
async def start_auto_post(body: AutoPostIn, s: Write, maker: Maker) -> AutoPostOut:
    """Your AI team makes the post for a calendar entry with no brief yet: code drafts the
    brief (covering the inspirations named) and sends it for review; after each approval
    the next writer starts by itself. 409 ``brief_exists`` when the entry has a brief."""
    async with tenant_session(s.ctx, maker) as session:
        row = await auto_posts.start(
            session,
            s.ctx,
            s.brand_id,
            auto_posts.StartIn(
                calendar_entry_id=body.calendar_entry_id,
                inspiration_ids=tuple(body.inspiration_ids),
                say=body.say,
                ahead=body.ahead,
            ),
        )
        return auto_post_out(await auto_posts.progress(session, row))


@router.get("/auto-posts", response_model=list[AutoPostOut])
async def list_auto_posts(s: Read, maker: Maker) -> list[AutoPostOut]:
    """Newest first, each with its stage."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            auto_post_out(await auto_posts.progress(session, row))
            for row in await auto_posts.listed(session, s.brand_id)
        ]


@router.get("/auto-posts/{auto_post_id}", response_model=AutoPostOut)
async def get_auto_post(auto_post_id: UUID, s: Read, maker: Maker) -> AutoPostOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await auto_posts.get(session, s.brand_id, auto_post_id)
        return auto_post_out(await auto_posts.progress(session, row))


class ProceedIn(BaseModel):
    asset_version_ids: list[UUID] = Field(
        default_factory=list,
        max_length=10,
        description="For the channel post: the brand's stored, licensed pictures or videos.",
    )


@router.post("/auto-posts/{auto_post_id}/proceed", response_model=AutoPostOut)
async def proceed_auto_post(
    auto_post_id: UUID, s: Write, maker: Maker, body: ProceedIn | None = None
) -> AutoPostOut:
    """Does the next step that needs no decision, as the person asking (409 ``waiting``
    while a person has to decide or a writer is at work; 422 ``picture_needed`` when the
    post's format shows media and none was picked)."""
    pictures = tuple(body.asset_version_ids) if body is not None else ()
    async with tenant_session(s.ctx, maker) as session:
        row = await auto_posts.get(session, s.brand_id, auto_post_id)
        return auto_post_out(await auto_posts.proceed(session, s.ctx, row, pictures))


class ApprovePostsIn(BaseModel):
    post_ids: list[UUID] = Field(
        default_factory=list,
        max_length=bulk_approval.MAX_POSTS,
        description="The AI team's posts to approve. Leave empty with ``month`` set to approve"
        " every post of that month that is ready.",
    )
    month: str | None = Field(
        default=None,
        pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$",
        description="YYYY-MM, the brand's own calendar month: approve every post of it that"
        " is ready for its yes.",
    )
    self_approve: bool = Field(
        default=False,
        description="The tick for posts you asked for yourself, which your role must allow"
        " (ADR-047).",
    )


class LeftOutOut(BaseModel):
    id: UUID
    code: str
    reason: str


class ApprovedPostsOut(BaseModel):
    approved: list[UUID] = Field(description="Posts approved: brief, main version and post.")
    left_out: list[LeftOutOut] = Field(description="Posts not approved, each with why.")


@router.post("/auto-posts/approve", response_model=ApprovedPostsOut)
async def approve_auto_posts(body: ApprovePostsIn, s: Read, maker: Maker) -> ApprovedPostsOut:
    """Approves one post, several, or every ready post of a month, in one click: for each, in
    the order they go out, its brief, its main version and its post, with the same rules as
    approving each alone (``content.approve``, checks passed, who may approve their own). A
    post that fails a rule is left out with its reason; the rest go through. Nothing is
    published."""
    if bool(body.post_ids) == (body.month is not None):
        raise ProblemError(422, "posts_or_month", "name the posts, or a month, not both")
    async with tenant_session(s.ctx, maker) as session:
        ids = body.post_ids
        if body.month is not None:
            ids = await bulk_approval.ready_in_month(
                session, s.brand_id, date.fromisoformat(f"{body.month}-01")
            )
            if not ids:
                raise ProblemError(409, "nothing_ready", "no post of that month is ready yet")
        done = await bulk_approval.approve(
            session, s.ctx, s.brand_id, ids, self_approve=body.self_approve
        )
    return ApprovedPostsOut(
        approved=done.approved,
        left_out=[LeftOutOut(id=x.id, code=x.code, reason=x.reason) for x in done.left_out],
    )


@router.get("/ai-tools", response_model=list[AiToolOut])
async def list_ai_tools(s: Read, request: Request, libs: Libraries) -> list[AiToolOut]:
    """The AI tools the Studio works with and whether each is on here."""
    settings: Settings = request.app.state.settings
    stock = [(lib.name, lib.label) for lib in libs.values()]
    return [
        AiToolOut(
            key=t.key,
            kind=t.kind,
            name=t.name,
            maker=t.maker,
            does=t.does,
            state=t.state,
        )
        for t in ai_tools.tools(settings, stock)
    ]
