"""Posts that can become video ads, and video plans (backlog H.8.1, H.8.2).

A post can become one when it is the brand's own published post and every asset it shows is
a stored image (not a video or template) whose licence is valid on the day. Candidates are
ranked by engagement rate on impressions, as measurement computes it; a post whose rate is
unavailable comes after those with one, newest first.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import licences
from mos.creative.models import KEPT_VERSION, AssetVersion, ChannelAdaptation, CreativeAsset
from mos.integrations.models import IntegrationAccount
from mos.measurement import posts as post_numbers
from mos.measurement.values import MetricValue
from mos.publishing.models import Publication
from mos.video import planner
from mos.video.models import VideoPlan

MAX_DAYS: Final = 90
MAX_POSTS: Final = 200
MAX_CANDIDATES: Final = 20
USABLE_LICENCES: Final = ("valid", "expiring")


class Candidate(BaseModel):
    publication_id: UUID
    adaptation_id: UUID
    channel: str
    url: str | None
    published_at: datetime
    images: int
    engagement_rate: MetricValue


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    publication_id: UUID
    seconds: int = Field(default=15, ge=1, le=600)


async def _images(
    session: AsyncSession, brand_id: UUID, adaptation: ChannelAdaptation, today: date
) -> list[planner.Image] | None:
    """The post's images in order, or ``None`` when any asset it shows cannot be used."""
    ids = list(adaptation.asset_version_ids)
    if not ids:
        return None
    rows = await session.execute(
        select(AssetVersion, CreativeAsset)
        .join(CreativeAsset, CreativeAsset.id == AssetVersion.asset_id)
        .where(AssetVersion.id.in_(ids), AssetVersion.brand_id == brand_id)
    )
    found = {v.id: (v, a) for v, a in rows}
    if len(found) != len(set(ids)):
        return None
    current = await licences.current(session, list({a.id for _, a in found.values()}))
    images: list[planner.Image] = []
    for version_id in ids:
        version, asset = found[version_id]
        usable = (
            asset.kind == "image"
            and asset.status == "active"
            and version.status in KEPT_VERSION
            and licences.state(current.get(asset.id), today) in USABLE_LICENCES
        )
        if not usable:
            return None
        images.append(planner.Image(version.id, version.width, version.height))
    return images


async def _rate(
    session: AsyncSession, brand_id: UUID, post: Publication, today: date
) -> MetricValue:
    account = (
        None
        if post.integration_account_id is None
        else await session.get(IntegrationAccount, post.integration_account_id)
    )
    if account is None or account.data_source_id is None or post.external_id is None:
        found = post_numbers.none_read("The post's account has no numbers stored here.")
    else:
        found = await post_numbers.post_metrics(
            session,
            brand_id,
            data_source_id=account.data_source_id,
            post_ref=post.external_id,
            today=today,
        )
    return next(v for v in found.values if v.kpi == "er_impressions")


async def candidates(
    session: AsyncSession,
    brand_id: UUID,
    *,
    days: int = 30,
    realm: Literal["live", "demo"] = "live",
) -> list[Candidate]:
    today = await licences.today(session, brand_id)
    since = datetime.now(UTC) - timedelta(days=min(days, MAX_DAYS))
    posts = (
        await session.scalars(
            select(Publication)
            .where(
                Publication.brand_id == brand_id,
                Publication.data_realm == realm,
                Publication.status == "published",
                Publication.published_at >= since,
            )
            .order_by(Publication.published_at.desc(), Publication.id)
            .limit(MAX_POSTS)
        )
    ).all()
    found: list[Candidate] = []
    for post in posts:
        adaptation = await session.get(ChannelAdaptation, post.adaptation_id)
        if adaptation is None or post.published_at is None:
            continue
        images = await _images(session, brand_id, adaptation, today)
        if images is None:
            continue
        found.append(
            Candidate(
                publication_id=post.id,
                adaptation_id=adaptation.id,
                channel=post.channel,
                url=post.url,
                published_at=post.published_at,
                images=len(images),
                engagement_rate=await _rate(session, brand_id, post, today),
            )
        )

    def rank(c: Candidate) -> tuple[int, float, float]:
        rate = c.engagement_rate
        value = float(rate.value) if rate.status == "ok" and rate.value is not None else 0.0
        return (0 if rate.status == "ok" else 1, -value, -c.published_at.timestamp())

    return sorted(found, key=rank)[:MAX_CANDIDATES]


async def _logo(session: AsyncSession, brand_id: UUID, today: date) -> UUID | None:
    rows = await session.execute(
        select(AssetVersion, CreativeAsset)
        .join(CreativeAsset, CreativeAsset.id == AssetVersion.asset_id)
        .where(
            CreativeAsset.brand_id == brand_id,
            CreativeAsset.kind == "logo",
            CreativeAsset.status == "active",
            CreativeAsset.data_realm == "live",
            AssetVersion.status.in_(KEPT_VERSION),
        )
        .order_by(AssetVersion.created_at.desc(), AssetVersion.id.desc())
        .limit(20)
    )
    pairs = list(rows)
    current = await licences.current(session, list({a.id for _, a in pairs}))
    for version, asset in pairs:
        if licences.state(current.get(asset.id), today) in USABLE_LICENCES:
            return version.id
    return None


async def make_plan(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: PlanIn
) -> VideoPlan:
    post = await session.get(Publication, body.publication_id)
    if post is None or post.brand_id != brand_id:
        raise not_found("post")
    if post.status != "published":
        raise ProblemError(409, "not_published", "only published posts become video ads")
    adaptation = await session.get(ChannelAdaptation, post.adaptation_id)
    today = await licences.today(session, brand_id)
    images = None if adaptation is None else await _images(session, brand_id, adaptation, today)
    if adaptation is None or images is None:
        raise ProblemError(
            409,
            "media_not_usable",
            "every image the post shows needs to be stored and licensed today",
        )
    try:
        plan = planner.plan(
            adaptation.copy, images, await _logo(session, brand_id, today), body.seconds
        )
    except planner.PlanError as e:
        raise ProblemError(422, e.code, e.detail) from e
    row = VideoPlan(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        publication_id=post.id,
        adaptation_id=adaptation.id,
        method=planner.METHOD,
        seconds=body.seconds,
        plan=plan,
        status="planned",
        data_realm=post.data_realm,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_plan.made",
        "video_plan",
        row.id,
        {"publication_id": str(post.id), "seconds": body.seconds, "scenes": len(plan["scenes"])},
    )
    await session.refresh(row)
    return row


async def get(session: AsyncSession, brand_id: UUID, plan_id: UUID) -> VideoPlan:
    row = await session.get(VideoPlan, plan_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("video plan")
    return row


async def plans(session: AsyncSession, brand_id: UUID, limit: int = 50) -> list[VideoPlan]:
    rows = await session.scalars(
        select(VideoPlan)
        .where(VideoPlan.brand_id == brand_id)
        .order_by(VideoPlan.created_at.desc(), VideoPlan.id)
        .limit(limit)
    )
    return list(rows)
