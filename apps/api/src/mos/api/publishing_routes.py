"""Publishing (backlog 5.1.1, 5.1.2, 5.3.1, 5.3.3): how each calendar placement is
published, how each of a brand's accounts publishes each format of its channel,
publications, and changes to published posts. Reading needs ``org.read`` or
``brand.read``; scheduling, rescheduling, cancelling and asking to edit or delete a post
need ``actions.execute``, the permission the Action Gateway checks for ``content.publish``,
``content.edit_published`` and ``content.delete``; a post's numbers (5.5.1) need
``analytics.read``. Making a new post from one that went out (reuse what worked) needs
``planning.write`` and ``creative.write``: it plans an entry and drafts its brief, and
sends nothing."""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, computed_field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, brand_scope, require
from mos.api.measurement_routes import ObservationOut, SourceOut, SyncRunOut, source_out
from mos.connectors import registry
from mos.connectors.sdk import Publishing
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import forbidden
from mos.measurement import post_timing
from mos.measurement.values import MetricValue
from mos.planning.models import CalendarEntry
from mos.publishing import capabilities, hero, reuse, timing
from mos.publishing import changes as post_changes
from mos.publishing import engine as publish_engine
from mos.publishing import service as publications
from mos.publishing.models import (
    CHANGE_KINDS,
    CHANGE_STATUSES,
    STATUSES,
    HeroScore,
    PostReuse,
    Publication,
)

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["publishing"])
OrgRead = Annotated[OrgContext, Depends(require("org.read"))]
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Analytics = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Publish = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Plan = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
IdemKey = Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")]
Status = Literal[STATUSES]  # type: ignore[valid-type]
ChangeKind = Literal[CHANGE_KINDS]  # type: ignore[valid-type]
ChangeStatus = Literal[CHANGE_STATUSES]  # type: ignore[valid-type]
Mode = Literal["api", "assisted"]


class PublishFormatOut(BaseModel):
    format: str
    mode: Mode
    reason: str = Field(description="Why a person posts it (assisted); empty for api.")


class PublishingOut(BaseModel):
    formats: list[PublishFormatOut]
    scopes: list[str] = Field(description="Scopes a sign-in must grant to publish by API.")
    platform_scheduling: bool = Field(
        description="The platform offers its own scheduling. Never used: posts go out on our "
        "schedule through the Action Gateway."
    )
    edits: bool
    deletes: bool
    verified_by: str
    daily_cap: int | None = Field(description="Posts per account in a moving 24 hours.")
    project_daily_cap: int | None = Field(description="Uploads per day for the API project.")
    post_cost_nanos: int | None = Field(description="USD nanos per post (pay-per-use APIs).")
    post_with_link_cost_nanos: int | None


def publishing_out(p: Publishing | None) -> PublishingOut | None:
    if p is None:
        return None
    return PublishingOut(
        formats=[
            PublishFormatOut(format=f.format, mode=f.mode, reason=f.reason) for f in p.formats
        ],
        scopes=list(p.scopes),
        platform_scheduling=p.platform_scheduling,
        edits=p.edits,
        deletes=p.deletes,
        verified_by=p.verified_by,
        daily_cap=p.daily_cap,
        project_daily_cap=p.project_daily_cap,
        post_cost_nanos=p.post_cost_nanos,
        post_with_link_cost_nanos=p.post_with_link_cost_nanos,
    )


class PlatformPublishingOut(BaseModel):
    platform: str
    version: str
    channel: str
    simulated: bool
    actions: list[str]
    publishing: PublishingOut | None
    docs: list[str]
    docs_reviewed_on: date | None


class PlacementOut(BaseModel):
    channel: str
    format: str
    platform: str | None = Field(description="None when no connector serves the channel.")
    simulated: bool
    mode: Mode
    reason: str


class AccountPublishingOut(BaseModel):
    account_id: UUID
    platform: str
    channel: str
    display_name: str
    data_realm: str
    status: str
    formats: list[PublishFormatOut]


@router.get("/publishing/platforms", response_model=list[PlatformPublishingOut])
async def list_platforms(ctx: OrgRead) -> Any:
    return [
        PlatformPublishingOut(
            platform=p.platform,
            version=p.version,
            channel=p.channel,
            simulated=p.simulated,
            actions=list(p.actions),
            publishing=publishing_out(p.publishing),
            docs=list(p.docs),
            docs_reviewed_on=p.docs_reviewed_on,
        )
        for p in (c.profile for c in registry.connectors().values())
    ]


@router.get("/publishing/placements", response_model=list[PlacementOut])
async def list_placements(ctx: OrgRead) -> Any:
    return [
        PlacementOut(
            channel=s.channel,
            format=s.format,
            platform=s.platform,
            simulated=s.simulated,
            mode=s.mode,
            reason=s.reason,
        )
        for s in capabilities.placements()
    ]


@router.get("/brands/{brand_id}/publishing/accounts", response_model=list[AccountPublishingOut])
async def list_account_modes(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        listed = await capabilities.account_modes(session, s.brand_id)
    return [
        AccountPublishingOut(
            account_id=a.account.id,
            platform=a.account.platform,
            channel=a.account.channel,
            display_name=a.account.display_name,
            data_realm=a.account.data_realm,
            status=a.account.status,
            formats=[
                PublishFormatOut(format=f.format, mode=f.mode, reason=f.reason) for f in a.formats
            ],
        )
        for a in listed
    ]


class PublicationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    adaptation_id: UUID
    integration_account_id: UUID | None = Field(
        default=None, description="None: a person posts it (assisted mode)."
    )
    scheduled_at: datetime | None = Field(
        default=None,
        description="With its UTC offset. Default: the calendar entry's planned time.",
    )
    idempotency_key: IdemKey


class PostedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=12, max_length=1000, description="The post's https link.")
    posted_at: datetime | None = Field(
        default=None, description="With its UTC offset. Default: now."
    )


class RescheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scheduled_at: datetime


class PublicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    adaptation_id: UUID
    calendar_entry_id: UUID = Field(description="The adaptation's calendar entry.")
    integration_account_id: UUID | None
    channel: str
    format: str
    mode: Mode
    mode_reason: str | None
    status: Status
    scheduled_at: datetime
    timezone: str
    content: dict[str, Any] = Field(description="What is sent, as approved.")
    attempts: int
    action_request_id: UUID | None = Field(description="The newest attempt's gateway request.")
    external_id: str | None
    url: str | None
    verified_at: datetime | None
    published_at: datetime | None
    reason: str | None
    data_realm: str
    scheduled_by: UUID
    posted_by: UUID | None
    cancelled_by: UUID | None
    cancelled_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @computed_field(  # type: ignore[prop-decorator]
        description=(
            "The latest it still goes out: an API post not sent by then (approved late, or "
            "the workers were down) is held for a new time (publish_late_limit_hours)."
        )
    )
    @property
    def send_by(self) -> datetime:
        return self.scheduled_at + publish_engine.late_limit()


@router.get("/brands/{brand_id}/publications", response_model=list[PublicationOut])
async def list_publications(
    s: Read,
    maker: Maker,
    adaptation_id: UUID | None = None,
    status: Annotated[Status | None, Query()] = None,
    calendar_from: date | None = None,
    calendar_to: date | None = None,
) -> Any:
    """Newest first (at most 200). With ``calendar_from`` and ``calendar_to``: the posts of
    the calendar entries planned between those days, as the calendar shows them."""
    async with tenant_session(s.ctx, maker) as session:
        return await publications.listed(
            session,
            s.brand_id,
            adaptation_id=adaptation_id,
            status=status,
            calendar_from=calendar_from,
            calendar_to=calendar_to,
        )


@router.post(
    "/brands/{brand_id}/publications",
    response_model=PublicationOut,
    status_code=201,
    responses={200: {"model": PublicationOut, "description": "Replay of the same request."}},
)
async def schedule_publication(
    body: PublicationIn, s: Publish, maker: Maker, response: Response
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        done = await publications.schedule(
            session,
            s.ctx,
            s.brand_id,
            publications.ScheduleIn(
                body.adaptation_id,
                body.integration_account_id,
                body.scheduled_at,
                body.idempotency_key,
            ),
        )
    # Raised after the commit, so the gateway's decision is kept.
    if done.problem is not None:
        raise done.problem
    if not done.created:
        response.status_code = 200
    return done.publication


@router.get("/brands/{brand_id}/publications/{publication_id}", response_model=PublicationOut)
async def get_publication(publication_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await publications.get(session, s.brand_id, publication_id)


@router.post(
    "/brands/{brand_id}/publications/{publication_id}/reschedule", response_model=PublicationOut
)
async def reschedule_publication(
    publication_id: UUID, body: RescheduleIn, s: Publish, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await publications.reschedule(
            session, s.ctx, s.brand_id, publication_id, body.scheduled_at
        )


@router.post(
    "/brands/{brand_id}/publications/{publication_id}/cancel", response_model=PublicationOut
)
async def cancel_publication(publication_id: UUID, s: Publish, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await publications.cancel(session, s.ctx, s.brand_id, publication_id)


@router.post(
    "/brands/{brand_id}/publications/{publication_id}/posted", response_model=PublicationOut
)
async def mark_posted(publication_id: UUID, body: PostedIn, s: Publish, maker: Maker) -> Any:
    """Assisted mode (5.3.5): a person posted it and gives its link, which must look like a
    post on the publication's channel. It stays unverified (``verified_at`` empty)."""
    async with tenant_session(s.ctx, maker) as session:
        return await publications.posted(
            session, s.ctx, s.brand_id, publication_id, body.url, body.posted_at
        )


class ChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: ChangeKind = Field(
        description="delete: take the post down. edit: send the text of the newer approved "
        "version of its adaptation (same media)."
    )
    idempotency_key: IdemKey


class PublicationChangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    publication_id: UUID
    integration_account_id: UUID
    channel: str
    kind: ChangeKind
    adaptation_id: UUID | None = Field(description="An edit: the version whose text it sends.")
    copy_: dict[str, Any] | None = Field(
        alias="copy", serialization_alias="copy", description="An edit: the text sent, by field."
    )
    status: ChangeStatus
    attempts: int
    action_request_id: UUID | None = Field(description="The newest attempt's gateway request.")
    verified_at: datetime | None = Field(description="When the platform's read showed it.")
    reason: str | None
    data_realm: str
    requested_by: UUID
    created_at: datetime
    updated_at: datetime


class VersionRef(BaseModel):
    id: UUID
    version: int


class ChangeableOut(BaseModel):
    """What can be done to a published post now; each ``*_reason`` says why not."""

    delete: bool
    delete_reason: str
    edit: bool
    edit_reason: str
    edit_version: VersionRef | None = Field(
        description="The newer approved version an edit would send."
    )


@router.get(
    "/brands/{brand_id}/publications/{publication_id}/changeable", response_model=ChangeableOut
)
async def publication_changeable(publication_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await publications.get(session, s.brand_id, publication_id)
        can = await post_changes.changeable(session, row)
        version = can.edit_version
        return ChangeableOut(
            delete=can.delete,
            delete_reason=can.delete_reason,
            edit=can.edit,
            edit_reason=can.edit_reason,
            edit_version=VersionRef(id=version.id, version=version.version)
            if version is not None
            else None,
        )


@router.get(
    "/brands/{brand_id}/publications/{publication_id}/changes",
    response_model=list[PublicationChangeOut],
)
async def list_publication_changes(publication_id: UUID, s: Read, maker: Maker) -> Any:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        await publications.get(session, s.brand_id, publication_id)
        return await post_changes.listed(session, s.brand_id, publication_id=publication_id)


@router.post(
    "/brands/{brand_id}/publications/{publication_id}/changes",
    response_model=PublicationChangeOut,
    status_code=201,
    responses={200: {"model": PublicationChangeOut, "description": "Replay of the same request."}},
)
async def request_publication_change(
    publication_id: UUID, body: ChangeIn, s: Publish, maker: Maker, response: Response
) -> Any:
    """Backlog 5.3.3: a person asks to edit or delete a post published by API. It is sent as
    ``content.edit_published`` or ``content.delete`` through the Action Gateway, as that
    person, by the change workflow; ``done`` once the platform's read shows it."""
    async with tenant_session(s.ctx, maker) as session:
        done = await post_changes.request(
            session,
            s.ctx,
            s.brand_id,
            publication_id,
            post_changes.ChangeIn(body.kind, body.idempotency_key),
        )
    if not done.created:
        response.status_code = 200
    return done.change


class PostMetricsOut(BaseModel):
    """A published post's numbers (backlog 5.5.1): each a ``MetricValue`` computed in code
    from the registry, with the observations it used and the stored platform responses
    they came from."""

    as_of: date | None = Field(description="The day the platform's numbers are as of.")
    values: list[MetricValue]
    observations: list[ObservationOut]
    runs: list[SyncRunOut] = Field(description="The platform responses, stored unchanged.")
    source: SourceOut | None


@router.get(
    "/brands/{brand_id}/publications/{publication_id}/metrics", response_model=PostMetricsOut
)
async def publication_metrics(publication_id: UUID, s: Analytics, maker: Maker) -> Any:
    now = datetime.now(UTC)
    async with tenant_session(s.ctx, maker) as session:
        found = await publications.metrics(session, s.brand_id, publication_id, today=now.date())
        return PostMetricsOut(
            as_of=found.as_of,
            values=found.values,
            observations=[ObservationOut.model_validate(o) for o in found.observations],
            runs=[SyncRunOut.model_validate(r) for r in found.runs],
            source=source_out(found.source, now) if found.source is not None else None,
        )


# Hero posts (backlog 7.3.2): reading and scoring need ``analytics.read``; scoring only
# stores numbers computed from what measurement and QA already hold.


class HeroComponentOut(BaseModel):
    key: str
    label: str = Field(description="Plain words for the component.")
    term: str = Field(description="The statistics or platform term behind it.")
    weight: int = Field(description="Its weight in hero_score@1, of 100.")
    status: Literal["ok", "unavailable"]
    value: str | None = Field(description="0 to 100, a decimal string.")
    reason: str | None = Field(description="Why it has no value (missing is never zero).")


class HeroReasonOut(BaseModel):
    text: str
    term: str


class ReuseOut(BaseModel):
    """The calendar entry and draft brief made from a post that went out."""

    publication_id: UUID
    calendar_entry_id: UUID
    brief_id: UUID
    planned_at: datetime
    timezone: str
    left_out: list[str] = Field(
        description="What of the old plan and brief could not come along, each with why."
    )
    created_at: datetime


def _reuse_out(row: PostReuse, entry: CalendarEntry) -> ReuseOut:
    return ReuseOut(
        publication_id=row.publication_id,
        calendar_entry_id=row.calendar_entry_id,
        brief_id=row.brief_id,
        planned_at=entry.planned_at,
        timezone=entry.timezone,
        left_out=row.left_out,
        created_at=row.created_at,
    )


class ReuseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planned_on: date | None = Field(
        default=None,
        description="The new post's day in the brand's time zone, from tomorrow; a week "
        "from today when left out. The time of day is the old post's.",
    )


class HeroPostOut(BaseModel):
    publication_id: UUID
    adaptation_id: UUID
    channel: str
    format: str
    url: str | None
    published_at: datetime | None
    data_realm: str
    as_of: date
    numbers_as_of: date | None
    score: MetricValue
    coverage: int = Field(description="Share of the weights whose component had a value.")
    candidate: bool
    components: list[HeroComponentOut]
    why: list[HeroReasonOut]
    performance: MetricValue | None = Field(description="Its engagement rate by impressions.")
    percentile: MetricValue | None
    robust_z: MetricValue | None
    computed_at: datetime
    reuse: ReuseOut | None = Field(
        description="A new post made from this one that is still planned ahead, if any."
    )


def _hero_out(
    row: HeroScore, pub: Publication, made: tuple[PostReuse, CalendarEntry] | None = None
) -> HeroPostOut:
    scored = hero.score(row.inputs)
    perf = row.inputs.get("performance") or {}
    labels = {c.key: c for c in hero.COMPONENTS}

    def mv(part: str) -> MetricValue | None:
        raw = perf.get(part)
        return MetricValue.model_validate(raw) if raw and "kpi" in raw else None

    return HeroPostOut(
        publication_id=row.publication_id,
        adaptation_id=pub.adaptation_id,
        channel=pub.channel,
        format=pub.format,
        url=pub.url,
        published_at=pub.published_at,
        data_realm=row.data_realm,
        as_of=row.as_of,
        numbers_as_of=row.inputs.get("numbers_as_of"),
        score=scored.score,
        coverage=row.coverage,
        candidate=row.candidate,
        components=[
            HeroComponentOut(label=labels[c["key"]].label, term=labels[c["key"]].term, **c)
            for c in row.components
        ],
        why=[
            HeroReasonOut(text=r.text, term=r.term) for r in hero.why(row, pub.channel, pub.format)
        ],
        performance=mv("value"),
        percentile=mv("percentile"),
        robust_z=mv("robust_z"),
        computed_at=row.computed_at,
        reuse=_reuse_out(*made) if made else None,
    )


async def _hero_list(
    session: AsyncSession, brand_id: UUID, rows: list[tuple[HeroScore, Publication]]
) -> list[HeroPostOut]:
    made = await reuse.open_for(session, brand_id, [p.id for _, p in rows], now=datetime.now(UTC))
    return [_hero_out(h, p, made.get(p.id)) for h, p in rows]


@router.get("/brands/{brand_id}/hero-posts", response_model=list[HeroPostOut])
async def list_hero_posts(s: Analytics, maker: Maker, candidates_only: bool = False) -> Any:
    """Each verified post's newest hero score: candidates first, then by score."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await hero.latest(session, s.brand_id, candidates_only=candidates_only)
        return await _hero_list(session, s.brand_id, rows)


@router.post("/brands/{brand_id}/hero-posts/refresh", response_model=list[HeroPostOut])
async def refresh_hero_posts(s: Analytics, maker: Maker) -> Any:
    """Scores every verified post of the last 90 days again, as of today (UTC)."""
    today = datetime.now(UTC).date()
    async with tenant_session(s.ctx, maker) as session:
        await hero.refresh(session, s.ctx, s.brand_id, today=today)
        rows = await hero.latest(session, s.brand_id)
        return await _hero_list(session, s.brand_id, rows)


@router.post(
    "/brands/{brand_id}/publications/{publication_id}/reuse",
    response_model=ReuseOut,
    status_code=201,
)
async def reuse_post(publication_id: UUID, body: ReuseIn, s: Plan, maker: Maker) -> ReuseOut:
    """Plans a new post like one that went out and drafts its brief from the old one
    (``mos.publishing.reuse``). Nothing is published: the draft goes through review, checks
    and approval like any other."""
    if "creative.write" not in s.ctx.permissions:
        raise forbidden("creative.write")
    async with tenant_session(s.ctx, maker) as session:
        made = await reuse.reuse(
            session,
            s.ctx,
            s.brand_id,
            publication_id,
            planned_on=body.planned_on,
            now=datetime.now(UTC),
        )
        await session.refresh(made.reuse)
        return _reuse_out(made.reuse, made.entry)


class BestTimeHourOut(BaseModel):
    hour: int = Field(description="Hour of day, 0 to 23, in the brand's time zone.")
    posts: int
    rate: MetricValue = Field(description="Median rate; unavailable under three posts.")


class BestTimeOut(BaseModel):
    """The hour of day the brand's own posts on a channel did best at (``best_time@1``),
    or why there is no suggestion yet."""

    channel: str
    status: Literal["suggested", "not_enough"]
    hour: int | None = Field(description="Hour of day, 0 to 23, in the brand's time zone.")
    time: str | None = Field(description="The hour as a wall-clock time, such as 18:00.")
    timezone: str
    basis: Literal["own_results"] = Field(
        description="Only ever the brand's own verified posts; never a general rule."
    )
    method: str
    reason: str | None = Field(description="Why there is no suggestion, in plain words.")
    caveat: str = Field(description="What the suggestion is not: a tested cause.")
    posts: int = Field(description="Posts on the channel with results in the window.")
    needed: int = Field(description="Posts with results a suggestion needs.")
    hour_posts: int = Field(description="Of them, posts that went out in the suggested hour.")
    hour_rate: MetricValue = Field(description="Median engagement rate of those posts.")
    other_rate: MetricValue = Field(description="Median rate of posts at any other time.")
    hours: list[BestTimeHourOut] = Field(description="Every hour posts went out in.")
    window_start: date
    window_end: date
    data_realm: str


@router.get("/brands/{brand_id}/publishing/best-times", response_model=list[BestTimeOut])
async def best_times(s: Read, maker: Maker) -> Any:
    """For each social channel, the time of day to suggest when a post is planned, from
    the brand's own verified posts of the last 180 days. Computed in code on every read."""
    async with tenant_session(s.ctx, maker) as session:
        zone, found = await timing.best_times(session, s.ctx, s.brand_id, now=datetime.now(UTC))
        return [
            BestTimeOut(
                channel=b.channel,
                status="suggested" if b.hour is not None else "not_enough",
                hour=b.hour,
                time=None if b.hour is None else f"{b.hour:02d}:00",
                timezone=zone,
                basis="own_results",
                method=post_timing.METHOD,
                reason=b.reason,
                caveat=post_timing.CAVEAT,
                posts=b.posts,
                needed=b.needed,
                hour_posts=b.hour_posts,
                hour_rate=b.hour_rate,
                other_rate=b.other_rate,
                hours=[BestTimeHourOut(hour=h.hour, posts=h.posts, rate=h.rate) for h in b.hours],
                window_start=b.window[0],
                window_end=b.window[1],
                data_realm=b.hour_rate.data_realm or "",
            )
            for b in found
        ]
