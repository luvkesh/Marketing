"""The campaign tree (backlog 3.4.1). Reading needs ``knowledge.read``; creating, editing and
moving a campaign need ``planning.write``. The rules (tree, dates, links, status moves) are
in ``mos.planning.campaigns``. Repeating a campaign on new dates, with its posts planned again
(``mos.planning.repeat``), needs ``planning.write`` and sends nothing. So does the campaign
creator (``mos.planning.series``): a campaign of post series, every post planned on the
Calendar, with a preview that plans nothing."""

from datetime import UTC, date, datetime, time
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.names import VisibleName
from mos.planning import campaigns as svc
from mos.planning import repeat as repeats
from mos.planning import series as series_svc
from mos.planning.models import CalendarEntry, Campaign, PostSeries
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["campaigns"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Status = Literal["planned", "active", "on_hold", "completed", "cancelled"]
CampaignType = Literal[
    "always_on", "launch", "seasonal", "promotion", "brand_building", "performance", "other"
]
KpiKey = Annotated[str, Field(min_length=1, max_length=60)]


class CampaignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: VisibleName = Field(min_length=1, max_length=200)
    campaign_type: CampaignType
    description: str | None = Field(default=None, max_length=5000)
    start_date: date
    end_date: date | None = Field(default=None, description="Included; none = open-ended.")
    parent_id: UUID | None = Field(
        default=None, description=f"Up to {svc.MAX_DEPTH} levels; inside the parent's dates."
    )
    objective_ids: list[UUID] = Field(default_factory=list, max_length=svc.MAX_OBJECTIVES)
    kpi_keys: list[KpiKey] = Field(
        default_factory=list, max_length=svc.MAX_KPIS, description="Keys of the KPI registry."
    )
    strategy_id: UUID | None = Field(default=None, description="An approved strategy version.")


class CampaignPatch(BaseModel):
    """Only the fields sent change. ``null`` clears the description, end date, parent or
    strategy."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    campaign_type: CampaignType | None = None
    description: str | None = Field(default=None, max_length=5000)
    start_date: date | None = None
    end_date: date | None = None
    parent_id: UUID | None = None
    objective_ids: list[UUID] | None = Field(default=None, max_length=svc.MAX_OBJECTIVES)
    kpi_keys: list[KpiKey] | None = Field(default=None, max_length=svc.MAX_KPIS)
    strategy_id: UUID | None = None


class CampaignMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "on_hold", "completed", "cancelled"]
    reason: str | None = Field(
        default=None, min_length=3, max_length=500, description="Required to hold or cancel."
    )


class CampaignOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    parent_id: UUID | None
    depth: int = Field(default=0, description="In the list: 0 = top level.")
    name: str
    campaign_type: CampaignType
    description: str | None
    start_date: date
    end_date: date | None
    status: Status
    status_reason: str | None
    objective_ids: list[UUID]
    kpi_keys: list[str]
    strategy_id: UUID | None
    repeated_from_id: UUID | None = Field(description="The campaign it was made again from.")
    data_realm: str
    created_by_type: str
    created_by_id: UUID | None
    created_at: datetime
    updated_at: datetime


class CampaignRepeatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: date | None = Field(
        default=None,
        description="The new first day, from tomorrow (the brand's time zone). Left out: the "
        "old dates moved forward by whole years until they start after today.",
    )
    with_posts: bool = Field(
        default=True, description="Plan its calendar entries again, moved by the same days."
    )


class CampaignRepeatOut(BaseModel):
    campaign: CampaignOut
    posts_planned: int
    left_out: list[str] = Field(
        description="What of the old campaign could not come along, each with why."
    )


class CampaignEntryOut(BaseModel):
    """A calendar entry linked to the campaign, with what it takes to change its status."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    topic: str
    channel: str
    format: str
    planned_at: datetime
    timezone: str
    status: str
    version: int
    series_id: UUID | None


REQUIRED = ("name", "campaign_type", "start_date", "objective_ids", "kpi_keys")


@router.get("/campaigns", response_model=list[CampaignOut])
async def list_campaigns(
    s: Read,
    maker: Maker,
    status: Annotated[list[Status] | None, Query()] = None,
    limit: Annotated[int | None, Query(ge=1, le=1000)] = None,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[CampaignOut]:
    """Tree order: each campaign, then its sub-campaigns, by start date. ``limit`` and
    ``offset`` read one page of that order (all of it by default)."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.tree(session, s.brand_id, status)
        rows = rows[offset : None if limit is None else offset + limit]
        return [
            CampaignOut.model_validate(c).model_copy(update={"depth": depth}) for c, depth in rows
        ]


@router.post("/campaigns", response_model=CampaignOut, status_code=201)
async def create_campaign(body: CampaignIn, s: Write, maker: Maker) -> Campaign:
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        campaign = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            svc.Fields(
                name=body.name,
                campaign_type=body.campaign_type,
                description=body.description,
                start_date=body.start_date,
                end_date=body.end_date,
                parent_id=body.parent_id,
                objective_ids=body.objective_ids,
                kpi_keys=body.kpi_keys,
                strategy_id=body.strategy_id,
            ),
        )
        await session.refresh(campaign)
        return campaign


@router.get("/campaigns/{campaign_id}", response_model=CampaignOut)
async def get_campaign(campaign_id: UUID, s: Read, maker: Maker) -> Campaign:
    async with tenant_session(s.ctx, maker) as session:
        return await svc.get(session, s.brand_id, campaign_id)


@router.get("/campaigns/{campaign_id}/entries", response_model=list[CampaignEntryOut])
async def list_campaign_entries(campaign_id: UUID, s: Read, maker: Maker) -> list[CalendarEntry]:
    """Every calendar entry linked to the campaign, whatever its day or status, in time order
    (at most 1,000): what cancelling the campaign must look at."""
    async with tenant_session(s.ctx, maker) as session:
        return await svc.entries(session, s.brand_id, campaign_id)


@router.patch("/campaigns/{campaign_id}", response_model=CampaignOut)
async def edit_campaign(campaign_id: UUID, body: CampaignPatch, s: Write, maker: Maker) -> Campaign:
    changes: dict[str, Any] = body.model_dump(exclude_unset=True)
    cleared = [k for k in REQUIRED if k in changes and changes[k] is None]
    if cleared:
        raise ProblemError(422, "validation_failed", "these fields cannot be null", cleared)
    async with tenant_session(s.ctx, maker) as session:
        campaign = await svc.update(session, s.ctx, s.brand_id, campaign_id, changes)
        await session.refresh(campaign)
        return campaign


@router.post("/campaigns/{campaign_id}/status", response_model=CampaignOut)
async def move_campaign(
    campaign_id: UUID, body: CampaignMoveIn, s: Write, maker: Maker
) -> Campaign:
    async with tenant_session(s.ctx, maker) as session:
        campaign = await svc.move(
            session, s.ctx, s.brand_id, campaign_id, target=body.status, reason=body.reason
        )
        await session.refresh(campaign)
        return campaign


@router.post("/campaigns/{campaign_id}/repeat", response_model=CampaignRepeatOut, status_code=201)
async def repeat_campaign(
    campaign_id: UUID, body: CampaignRepeatIn, s: Write, maker: Maker
) -> CampaignRepeatOut:
    """A new planned campaign like this one on new dates, with its posts planned again as
    calendar entries. Nothing is published and no content is copied."""
    async with tenant_session(s.ctx, maker) as session:
        made = await repeats.repeat(
            session,
            s.ctx,
            s.brand_id,
            campaign_id,
            start_date=body.start_date,
            with_posts=body.with_posts,
            now=datetime.now(UTC),
        )
        await session.refresh(made.campaign)
        return CampaignRepeatOut(
            campaign=CampaignOut.model_validate(made.campaign),
            posts_planned=made.posts_planned,
            left_out=made.left_out,
        )


# The campaign creator: post series (``mos.planning.series``).
Story = Literal["theme", "build_up", "explainer", "before_events"]
ScheduleKind = Literal["daily", "weekly", "every_n_days", "dates", "events"]
MAX = series_svc.MAX_POSTS


class PostSeriesEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: VisibleName = Field(min_length=1, max_length=120, examples=["Mumbai Indians vs Chennai"])
    starts_at: datetime = Field(description="Wall-clock start in the brand's time zone.")


class PostSeriesScheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: ScheduleKind
    start_date: date | None = Field(
        default=None,
        description="Repeating schedules: the first day. Left out: the day after the series "
        "before it ends (or today).",
    )
    end_date: date | None = Field(default=None, description="Included.")
    count: int | None = Field(default=None, ge=1, le=MAX, description="How many posts.")
    weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(
        default_factory=list, max_length=7, description="weekly: 0 = Monday … 6 = Sunday."
    )
    every: int = Field(
        default=1, ge=1, le=60, description="weekly: every N weeks. every_n_days: every N days."
    )
    dates: list[date] = Field(default_factory=list, max_length=MAX)
    events: list[PostSeriesEventIn] = Field(default_factory=list, max_length=MAX)
    post_time: time = Field(default=time(11, 0), description="Time of day of each post.")
    lead_hours: int = Field(
        default=3, ge=0, le=series_svc.MAX_LEAD_HOURS, description="events: hours before each."
    )


class PostSeriesPartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=200, description="Left empty: Part 1, Part 2 …")
    story: Story
    theme: str = Field(min_length=1, max_length=200, examples=["Foodie Friday"])
    notes: str | None = Field(default=None, max_length=2000)
    ideas: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list,
        max_length=MAX,
        description="An idea for post 1, 2 …; empty ones follow the story.",
    )
    schedule: PostSeriesScheduleIn
    channel: str = Field(min_length=1, max_length=30)
    format: str = Field(min_length=1, max_length=30)


class CampaignSeriesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: VisibleName = Field(min_length=1, max_length=200)
    campaign_type: CampaignType = "other"
    description: str | None = Field(default=None, max_length=5000)
    objective_id: UUID = Field(description="The goal every post serves.")
    kpi_key: KpiKey = Field(description="The number that judges every post.")
    parts: list[PostSeriesPartIn] = Field(min_length=1, max_length=series_svc.MAX_PARTS)


class PostSeriesFollowUpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    part: PostSeriesPartIn
    objective_id: UUID | None = Field(default=None, description="Left out: the campaign's.")
    kpi_key: KpiKey | None = Field(default=None, description="Left out: the campaign's.")


class PostSeriesPostPreviewOut(BaseModel):
    number: int
    planned_local: datetime = Field(description="Wall-clock time in the brand's time zone.")
    topic: str
    brief: str
    event: str | None


class PostSeriesPartPreviewOut(BaseModel):
    name: str
    story: Story
    posts: list[PostSeriesPostPreviewOut]
    left_out: list[str]


class PostSeriesPreviewOut(BaseModel):
    timezone: str
    parts: list[PostSeriesPartPreviewOut]
    post_count: int


class PostSeriesPostOut(BaseModel):
    id: UUID
    number: int
    topic: str
    planned_at: datetime
    timezone: str
    status: str
    version: int


class PostSeriesOut(BaseModel):
    id: UUID
    part: int
    name: str
    story: Story
    theme: str
    notes: str | None
    schedule_kind: ScheduleKind
    schedule: dict[str, Any]
    channel: str
    format: str
    objective_id: UUID
    kpi_key: str
    post_count: int
    data_realm: str
    created_at: datetime
    posts: list[PostSeriesPostOut]


class CampaignSeriesOut(BaseModel):
    campaign: CampaignOut
    series: list[PostSeriesOut]
    posts_planned: int
    left_out: list[str] = Field(description="Posts that could not be planned, each with why.")
    notes: list[str] = Field(
        default_factory=list,
        description="What else changed, such as the campaign's end day moving to its last post.",
    )


def _part(body: PostSeriesPartIn) -> series_svc.Part:
    s = body.schedule
    return series_svc.Part(
        name=body.name,
        story=body.story,
        theme=body.theme.strip(),
        notes=body.notes,
        ideas=body.ideas,
        channel=body.channel,
        format=body.format,
        schedule=series_svc.Schedule(
            kind=s.kind,
            start_date=s.start_date,
            end_date=s.end_date,
            count=s.count,
            weekdays=s.weekdays,
            every=s.every,
            dates=s.dates,
            events=[
                series_svc.Event(e.name.strip(), e.starts_at.replace(tzinfo=None)) for e in s.events
            ],
            post_time=s.post_time.replace(tzinfo=None),
            lead_hours=s.lead_hours,
        ),
    )


def _preview_out(brand: Brand, plans: list[series_svc.PartPlan]) -> PostSeriesPreviewOut:
    return PostSeriesPreviewOut(
        timezone=brand.timezone,
        parts=[
            PostSeriesPartPreviewOut(
                name=p.part.name.strip() or f"Part {i}",
                story=p.part.story,
                posts=[
                    PostSeriesPostPreviewOut(
                        number=x.number,
                        planned_local=x.planned_local,
                        topic=x.topic,
                        brief=x.brief,
                        event=x.event,
                    )
                    for x in p.posts
                ],
                left_out=p.left_out,
            )
            for i, p in enumerate(plans, start=1)
        ],
        post_count=sum(len(p.posts) for p in plans),
    )


def _series_out(s: PostSeries, entries: list[CalendarEntry]) -> PostSeriesOut:
    return PostSeriesOut.model_validate(
        {
            **{k: getattr(s, k) for k in PostSeriesOut.model_fields if k != "posts"},
            "posts": [
                PostSeriesPostOut(
                    id=e.id,
                    number=e.series_number or 0,
                    topic=e.topic,
                    planned_at=e.planned_at,
                    timezone=e.timezone,
                    status=e.status,
                    version=e.version,
                )
                for e in entries
            ],
        }
    )


async def _made_out(session: Any, s: BrandScope, made: series_svc.Made) -> CampaignSeriesOut:
    await session.refresh(made.campaign)
    rows = await series_svc.of_campaign(session, s.brand_id, made.campaign.id)
    new = {x.id for x in made.series}
    return CampaignSeriesOut(
        campaign=CampaignOut.model_validate(made.campaign),
        series=[_series_out(x, entries) for x, entries in rows if x.id in new],
        posts_planned=made.posts_planned,
        left_out=made.left_out,
        notes=made.notes,
    )


async def _brand_of(session: Any, brand_id: UUID) -> Brand:
    brand: Brand | None = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand


@router.post("/campaign-series/preview", response_model=PostSeriesPreviewOut)
async def preview_campaign_series(
    body: CampaignSeriesIn, s: Write, maker: Maker
) -> PostSeriesPreviewOut:
    """The days, topics and notes the campaign's posts would get. Plans nothing."""
    async with tenant_session(s.ctx, maker) as session:
        brand = await _brand_of(session, s.brand_id)
        plans = await series_svc.preview(
            session, s.brand_id, [_part(p) for p in body.parts], now=datetime.now(UTC)
        )
        return _preview_out(brand, plans)


@router.post("/campaign-series", response_model=CampaignSeriesOut, status_code=201)
async def create_campaign_series(
    body: CampaignSeriesIn, s: Write, maker: Maker
) -> CampaignSeriesOut:
    """A new planned campaign of post series, every post a planned calendar entry with notes
    for the AI writer. Nothing is written, published or sent."""
    async with tenant_session(s.ctx, maker) as session:
        await _brand_of(session, s.brand_id)
        made = await series_svc.create(
            session,
            s.ctx,
            s.brand_id,
            name=body.name,
            campaign_type=body.campaign_type,
            description=body.description,
            objective_id=body.objective_id,
            kpi_key=body.kpi_key,
            parts=[_part(p) for p in body.parts],
            now=datetime.now(UTC),
        )
        return await _made_out(session, s, made)


@router.get("/campaigns/{campaign_id}/series", response_model=list[PostSeriesOut])
async def list_campaign_series(campaign_id: UUID, s: Read, maker: Maker) -> list[PostSeriesOut]:
    """The campaign's series in order, each with its posts in order."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await series_svc.of_campaign(session, s.brand_id, campaign_id)
        return [_series_out(x, entries) for x, entries in rows]


# The most campaigns one batch read of series takes (a page of the campaigns list).
SERIES_BATCH_MAX = 100


class CampaignSeriesListOut(BaseModel):
    campaign_id: UUID
    series: list[PostSeriesOut]


@router.get("/campaign-series", response_model=list[CampaignSeriesListOut])
async def list_series_of_campaigns(
    s: Read,
    maker: Maker,
    campaign_id: Annotated[list[UUID], Query(min_length=1, max_length=SERIES_BATCH_MAX)],
) -> list[CampaignSeriesListOut]:
    """The series of up to 100 campaigns at once, in the order asked, so a list of
    campaigns reads them in one call (not one per campaign). Campaigns without series, or
    not of this brand, come back with none."""
    async with tenant_session(s.ctx, maker) as session:
        found = await series_svc.of_campaigns(session, s.brand_id, campaign_id)
    return [
        CampaignSeriesListOut(
            campaign_id=c, series=[_series_out(x, entries) for x, entries in found.get(c, [])]
        )
        for c in dict.fromkeys(campaign_id)
    ]


@router.post("/campaigns/{campaign_id}/series/preview", response_model=PostSeriesPreviewOut)
async def preview_follow_up(
    campaign_id: UUID, body: PostSeriesFollowUpIn, s: Write, maker: Maker
) -> PostSeriesPreviewOut:
    async with tenant_session(s.ctx, maker) as session:
        brand = await _brand_of(session, s.brand_id)
        await svc.get(session, s.brand_id, campaign_id)
        plans = await series_svc.preview(
            session,
            s.brand_id,
            [_part(body.part)],
            now=datetime.now(UTC),
            campaign_id=campaign_id,
        )
        return _preview_out(brand, plans)


@router.post("/campaigns/{campaign_id}/series", response_model=CampaignSeriesOut, status_code=201)
async def add_follow_up(
    campaign_id: UUID, body: PostSeriesFollowUpIn, s: Write, maker: Maker
) -> CampaignSeriesOut:
    """A further series on the campaign, by default from the day after its last series."""
    async with tenant_session(s.ctx, maker) as session:
        made = await series_svc.add(
            session,
            s.ctx,
            s.brand_id,
            campaign_id,
            _part(body.part),
            objective_id=body.objective_id,
            kpi_key=body.kpi_key,
            now=datetime.now(UTC),
        )
        return await _made_out(session, s, made)
