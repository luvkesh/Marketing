"""A post from a picture (Snap a photo, get a post; backlog S.4): one stored picture of the
brand becomes a planned post whose caption the brand's writers write and people approve,
using the steps that exist for any content.

A person starts it (``start``) for a stored picture with a usable licence that fits the
format: code plans a calendar entry for the channel and format, drafts its brief from what
the picture shows (the person's own words as topic and key message, with what they want
said in the notes) and sends the brief for review. ``photo_post`` keeps the entry, the
picture and who started it; nothing else is stored, so its stage (``progress``) is always
read from the rows it leads to and cannot drift from them.

``proceed`` does the next step that needs no decision, in the name of the person who asks:

- a draft brief is sent for review;
- an approved brief gets master content written (``mos.creative.production``: the
  copywriter and the Brand Guardian);
- approved master content gets the post written for the format, showing the picture
  (``mos.creative.adaptation_production``: the social writer).

Every decision stays a person's, as for any content: approving the brief, the content and
the post, each by someone other than its writer. ``proceed`` never approves anything and is
refused (409 ``waiting``) while a person has to decide or a writer is at work. Once a person
approves the brief or the content, ``after_approval`` does the step that follows in the
name of the person who started the post (with their permissions as they are then).

Nothing here publishes: an approved post is scheduled in Publishing like any other, through
the Action Gateway.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import adaptation_production, ahead, briefs, claims, production
from mos.creative.models import (
    OPEN_PRODUCTION,
    AdaptationProduction,
    AssetVersion,
    ChannelAdaptation,
    ContentBrief,
    ContentProduction,
    CreativeAsset,
    MasterContent,
    PhotoPost,
)
from mos.iam import service as iam
from mos.objectives.models import BusinessObjective, KpiTarget
from mos.planning import calendar
from mos.planning.models import CalendarEntry
from mos.tenancy.models import Brand

DEFAULT_KPI: Final = "er_impressions"
# By a goal's kind, the KPI its posts start on while the goal has no KPI target (r1-03):
# a sales goal is judged by sales, leads by leads, traffic by visits, awareness by reach.
# Ids from the versioned KPI registry only (tests/test_photo_posts.py checks them); the web
# keeps the same table (apps/web/lib/inspirations.ts KIND_KPI, checked against this one).
KIND_KPI: Final[dict[str, str]] = {
    "brand_awareness": "unique_reach",
    "product_launch": "unique_reach",
    "market_expansion": "unique_reach",
    "engagement": "er_impressions",
    "website_traffic": "sessions",
    "lead_generation": "qualified_leads",
    "sales": "first_party_revenue",
    "profitability": "first_party_revenue",
}
MAX_ABOUT: Final = 200
MAX_SAY: Final = 1000
MAX_LISTED: Final = 200
STAGES: Final = (
    "brief_draft",
    "brief_review",
    "brief_rejected",
    "content_to_write",
    "content_writing",
    "content_draft",
    "content_review",
    "post_to_write",
    "post_writing",
    "post_draft",
    "post_review",
    "ready",
    "cancelled",
)
# Stages ``proceed`` moves on, each with what it does.
NEXT_STEPS: Final = {
    "brief_draft": "send the brief for review",
    "content_to_write": "have the content written",
    "post_to_write": "have the caption written",
}
# What ``after_approval`` does by itself.
AUTO_STEPS: Final = ("content_to_write", "post_to_write")
_WAITING: Final = {
    "brief_review": "A person other than its writer approves or rejects the brief.",
    "brief_rejected": "The brief was rejected: write a new version of it.",
    "content_writing": "The writer is at work on the content.",
    "content_draft": "A draft of the content waits to be sent for its checks.",
    "content_review": "A person other than its writer approves or rejects the content.",
    "post_writing": "The writer is at work on the caption.",
    "post_draft": "A draft of the post waits to be sent for its checks.",
    "post_review": "A person other than its writer approves or rejects the post.",
    "ready": "The post is approved: schedule it in Publishing.",
    "cancelled": "The calendar entry was cancelled.",
}


@dataclass(frozen=True)
class StartIn:
    asset_version_id: UUID
    # What the picture shows, in the person's words.
    about: str
    channel: str
    format: str
    objective_id: UUID
    # None: the goal's main KPI (``DEFAULT_KPI`` for a goal without KPI targets).
    kpi_key: str | None = None
    # What the person wants said (an offer, an occasion), if anything.
    say: str | None = None
    # Wall-clock time in the brand's time zone; None: the next full hour.
    planned_local: datetime | None = None


@dataclass(frozen=True)
class Progress:
    row: PhotoPost
    entry: CalendarEntry | None
    stage: str
    # What ``proceed`` does now, or None while it waits (``waiting`` says on what).
    next_step: str | None
    waiting: str | None
    brief: ContentBrief | None = None
    production: ContentProduction | None = None
    master: MasterContent | None = None
    post_production: AdaptationProduction | None = None
    post: ChannelAdaptation | None = None


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person plans a post from a picture")
    return ctx.user_id


def _needs(ctx: OrgContext, permission: str) -> None:
    if permission not in ctx.permissions:
        raise ProblemError(403, "forbidden", f"this step needs '{permission}'")


def _brand_access(ctx: OrgContext, brand_id: UUID) -> None:
    """The AI team works as the person who asked only while they may still work on the
    brand (an owner can narrow a member's brands after they asked)."""
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise ProblemError(
            403,
            "brand_access_lost",
            "The person who asked no longer works on this brand, so the AI team waits"
            " for someone who does to carry on.",
        )


def _next_hour(brand: Brand) -> datetime:
    now = datetime.now(calendar.zone(brand)).replace(tzinfo=None)
    return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def brief_values(about: str, say: str | None) -> dict[str, object]:
    """The first brief of a photo post, from the person's words (see the module docstring)."""
    # Read by people on the brief and by the writers: plain words for both.
    notes = (
        f"A post that shows the brand's own picture of {about}. The caption is about what "
        "the picture shows, in the brand's voice, and says nothing the picture does not "
        "show. Any figure, price or promise comes from an approved claim."
    )
    if say:
        notes += f"\n\nWhat to say: {say}"
    return {"topic": about, "key_messages": [f"Shows {about}"[:300]], "notes": notes}


def kind_kpi(category: str | None) -> str:
    """The KPI of a goal's kind, for a goal with no KPI target yet."""
    return KIND_KPI.get(category or "", DEFAULT_KPI)


async def _goal_kpi(session: AsyncSession, objective_id: UUID) -> str:
    """The one rule for a new post's KPI, as the web's goalKpi (lib/inspirations.ts): the
    goal's main KPI target (primary, else the first), so the post is judged by what the
    goal tracks; for a goal with no KPI targets yet, the KPI of its kind (``KIND_KPI``),
    else ``DEFAULT_KPI``."""
    found = await session.scalar(
        select(KpiTarget.kpi_key)
        .where(KpiTarget.objective_id == objective_id)
        .order_by(KpiTarget.is_primary.desc(), KpiTarget.created_at)
        .limit(1)
    )
    if found:
        return found
    category = await session.scalar(
        select(BusinessObjective.category).where(BusinessObjective.id == objective_id)
    )
    return kind_kpi(category)


async def _picture(session: AsyncSession, brand_id: UUID, version_id: UUID) -> AssetVersion:
    version = await session.get(AssetVersion, version_id)
    if version is None or version.brand_id != brand_id:
        raise not_found("picture")
    asset = await session.get(CreativeAsset, version.asset_id)
    if asset is None or asset.kind != "image" or asset.status != "active":
        raise ProblemError(422, "not_a_picture", "a post is planned for one of the pictures")
    if version.status != "stored":
        raise ProblemError(409, "picture_not_ready", "the picture is still being checked")
    return version


async def start(session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: StartIn) -> PhotoPost:
    """Plans the post, drafts its brief and sends it for review (see the module
    docstring)."""
    who = _person(ctx)
    _needs(ctx, "creative.write")
    about = " ".join(body.about.split())
    say = " ".join(body.say.split()) if body.say else None
    if not about or len(about) > MAX_ABOUT:
        raise ProblemError(
            422, "about_required", f"say what the picture shows in up to {MAX_ABOUT} characters"
        )
    if say is not None and len(say) > MAX_SAY:
        raise ProblemError(422, "say_too_long", f"keep it to {MAX_SAY} characters")
    version = await _picture(session, brand_id, body.asset_version_id)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    planned = body.planned_local or _next_hour(brand)
    target = adaptation_production.TargetIn(body.channel, body.format, (version.id,))
    on = max(planned.date(), await claims.today(session, brand_id))
    unfit = await adaptation_production.unfit(session, brand_id, target, on)
    if unfit:
        raise ProblemError(
            422,
            "picture_unfit",
            "the picture does not fit this kind of post or is not licensed for it",
            unfit,
        )
    entry = await calendar.create(
        session,
        ctx,
        brand_id,
        calendar.Fields(
            topic=about,
            brief=None,
            objective_id=body.objective_id,
            kpi_key=body.kpi_key or await _goal_kpi(session, body.objective_id),
            campaign_id=None,
            pillar_key=None,
            audience_segment_id=None,
            opportunity_id=None,
            channel=body.channel,
            format=body.format,
            planned_local=planned,
        ),
        reason="A post from a picture",
    )
    row = PhotoPost(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        asset_version_id=version.id,
        calendar_entry_id=entry.id,
        started_by=who,
        data_realm=entry.data_realm,
    )
    session.add(row)
    await session.flush()
    brief = await briefs.create(session, ctx, brand_id, entry.id, values=brief_values(about, say))
    await briefs.move(
        session,
        ctx,
        brand_id,
        brief.id,
        target="in_review",
        note=None,
        now=datetime.now(UTC),
    )
    await audit.record(
        session,
        ctx,
        "creative.photo_post_started",
        "photo_post",
        row.id,
        {
            "brand_id": str(brand_id),
            "asset_version_id": str(version.id),
            "calendar_entry_id": str(entry.id),
            "brief_id": str(brief.id),
            "channel": body.channel,
            "format": body.format,
        },
    )
    return row


async def get(session: AsyncSession, brand_id: UUID, post_id: UUID) -> PhotoPost:
    row = await session.get(PhotoPost, post_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("photo post")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, asset_version_id: UUID | None = None
) -> list[PhotoPost]:
    query = select(PhotoPost).where(PhotoPost.brand_id == brand_id)
    if asset_version_id is not None:
        query = query.where(PhotoPost.asset_version_id == asset_version_id)
    rows = await session.scalars(
        query.order_by(PhotoPost.created_at.desc(), PhotoPost.id).limit(MAX_LISTED)
    )
    return list(rows)


@dataclass(frozen=True)
class Stage:
    """Where a post planned for a calendar entry is, read from the rows it leads to."""

    entry: CalendarEntry | None
    stage: str
    brief: ContentBrief | None = None
    production: ContentProduction | None = None
    master: MasterContent | None = None
    post_production: AdaptationProduction | None = None
    post: ChannelAdaptation | None = None


async def progress(session: AsyncSession, row: PhotoPost) -> Progress:
    """Where the post is, read from the rows it leads to (see the module docstring)."""
    found = await stage_of(session, row.calendar_entry_id)
    stage = found.stage
    return Progress(
        row,
        found.entry,
        stage,
        NEXT_STEPS.get(stage),
        None if stage in NEXT_STEPS else _WAITING[stage],
        found.brief,
        found.production,
        found.master,
        found.post_production,
        found.post,
    )


async def stage_of(session: AsyncSession, calendar_entry_id: UUID) -> Stage:
    """The stage of the post an entry plans, from its newest brief, content and post (also
    used by ``mos.creative.auto_posts``). A post written ahead (``mos.creative.ahead``) goes
    on past a brief or main version that waits for its yes once it could be approved."""
    found: dict[str, object] = {}
    entry = await session.get(CalendarEntry, calendar_entry_id)

    def at(stage: str) -> Stage:
        return Stage(entry, stage, **found)  # type: ignore[arg-type]

    if entry is None or entry.status == "cancelled":
        return at("cancelled")
    brief: ContentBrief | None = await session.scalar(
        select(ContentBrief)
        .where(ContentBrief.calendar_entry_id == entry.id)
        .order_by(ContentBrief.version.desc())
        .limit(1)
    )
    found["brief"] = brief
    if brief is None or brief.status == "rejected":
        return at("brief_rejected")
    if not await ahead.brief_written_from(session, brief):
        return at("brief_draft" if brief.status == "draft" else "brief_review")

    master: MasterContent | None = await session.scalar(
        select(MasterContent)
        .where(MasterContent.brief_id == brief.id)
        .order_by(MasterContent.version.desc())
        .limit(1)
    )
    made: ContentProduction | None = await session.scalar(
        select(ContentProduction)
        .where(ContentProduction.brief_id == brief.id)
        .order_by(ContentProduction.created_at.desc(), ContentProduction.id.desc())
        .limit(1)
    )
    found |= {"master": master, "production": made}
    if made is not None and made.status in OPEN_PRODUCTION:
        return at("content_writing")
    if master is None or master.status in ("rejected", "superseded"):
        return at("content_to_write")
    if master.status == "draft":
        # No request to the writer is open (checked above), so the draft is a person's (or one
        # sent back to draft): it waits for them, the AI team is not at work on it.
        return at("content_draft")
    if master.status == "in_qa" and not await ahead.master_written_from(session, master):
        return at("content_review")

    post: ChannelAdaptation | None = await session.scalar(
        select(ChannelAdaptation)
        .where(
            ChannelAdaptation.master_content_id == master.id,
            ChannelAdaptation.channel == entry.channel,
            ChannelAdaptation.format == entry.format,
        )
        .order_by(ChannelAdaptation.version.desc())
        .limit(1)
    )
    post_made: AdaptationProduction | None = await session.scalar(
        select(AdaptationProduction)
        .where(AdaptationProduction.master_content_id == master.id)
        .order_by(AdaptationProduction.created_at.desc(), AdaptationProduction.id.desc())
        .limit(1)
    )
    found |= {"post": post, "post_production": post_made}
    if post_made is not None and post_made.status in OPEN_PRODUCTION:
        return at("post_writing")
    if post is None or post.status in ("rejected", "superseded"):
        return at("post_to_write")
    if post.status == "draft":
        return at("post_draft")
    if post.status == "in_qa":
        return at("post_review")
    return at("ready")


async def proceed(session: AsyncSession, ctx: OrgContext, row: PhotoPost) -> Progress:
    """Does the next step that needs no decision (see the module docstring), as ``ctx``."""
    _person(ctx)
    _needs(ctx, "creative.write")
    _brand_access(ctx, row.brand_id)
    current = await progress(session, row)
    if current.next_step is None:
        raise ProblemError(409, "waiting", current.waiting or "nothing to do now")
    stage = current.stage
    if stage == "brief_draft":
        assert current.brief is not None  # noqa: S101 (its stage)
        await briefs.move(
            session,
            ctx,
            row.brand_id,
            current.brief.id,
            target="in_review",
            note=None,
            now=datetime.now(UTC),
        )
    elif stage == "content_to_write":
        assert current.brief is not None  # noqa: S101 (its stage)
        await production.request(session, ctx, row.brand_id, current.brief.id)
    elif stage == "post_to_write":
        assert current.master is not None  # noqa: S101 (its stage)
        assert current.entry is not None  # noqa: S101 (its stage)
        await adaptation_production.request(
            session,
            ctx,
            row.brand_id,
            current.master.id,
            [
                adaptation_production.TargetIn(
                    current.entry.channel, current.entry.format, (row.asset_version_id,)
                )
            ],
        )
    await audit.record(
        session,
        ctx,
        "creative.photo_post_proceeded",
        "photo_post",
        row.id,
        {"brand_id": str(row.brand_id), "stage": stage, "step": current.next_step},
    )
    return await progress(session, row)


async def after_approval(
    session: AsyncSession, brand_id: UUID, calendar_entry_id: UUID
) -> Progress | None:
    """After a person approved a brief or content of this entry: when it plans a photo
    post, the step that follows, as its starter. Done in a savepoint, so the approval
    stands when a step is refused; the refusal is audited (``creative.photo_post_held``)
    and the post waits for ``proceed``."""
    row: PhotoPost | None = await session.scalar(
        select(PhotoPost).where(
            PhotoPost.calendar_entry_id == calendar_entry_id, PhotoPost.brand_id == brand_id
        )
    )
    if row is None:
        return None
    ctx = OrgContext(row.organization_id, "system", None)
    try:
        async with session.begin_nested():
            starter = await iam.context_for(session, row.organization_id, row.started_by)
            current = await progress(session, row)
            while current.stage in AUTO_STEPS:
                current = await proceed(session, starter, row)
    except ProblemError as exc:
        await audit.record(
            session,
            ctx,
            "creative.photo_post_held",
            "photo_post",
            row.id,
            {"brand_id": str(brand_id), "code": exc.code, "reason": exc.title[:300]},
        )
    return await progress(session, row)
