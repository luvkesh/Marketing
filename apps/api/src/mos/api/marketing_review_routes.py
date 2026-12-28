"""The weekly marketing review (backlog H.5.1, H.5.2, ``mos.marketing_review``): last week's
facts against the week before and the top three things to do. Reading and making one need
``analytics.read`` (as a results report does); a week has one review, made again in place
when late data changed its numbers.

The morning page (``daily@1``, "The Daily Grow" in the app): yesterday's numbers against the
day before, worked out when read and never stored, with the same right."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.marketing_review import daily, service
from mos.marketing_review.models import MarketingReview

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["weekly review"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]


class ReviewActionOut(BaseModel):
    key: str
    title: str
    why: str
    page: str = Field(description="Where to act: a page of the brand, such as approvals.")
    facts: list[str] = Field(description="The keys of the facts it rests on.")


class WeeklyReviewOut(BaseModel):
    id: UUID
    week_start: date
    week_end: date
    timezone: str
    method: str
    facts: list[dict[str, Any]] = Field(
        description="Each with key, kind, label and its numbers as MetricValue envelopes."
    )
    actions: list[ReviewActionOut]
    data_realm: str
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime = Field(
        description="When it was last made again because late data changed its numbers "
        "(equal to created_at when never)."
    )


class MakeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    realm: Literal["live", "demo"] = "live"


def review_out(row: MarketingReview) -> WeeklyReviewOut:
    return WeeklyReviewOut(
        id=row.id,
        week_start=row.week_start,
        week_end=row.week_end,
        timezone=row.timezone,
        method=row.method,
        facts=row.facts,
        actions=[ReviewActionOut.model_validate(a) for a in row.actions],
        data_realm=row.data_realm,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.post("/weekly-reviews", response_model=WeeklyReviewOut)
async def make_review(body: MakeIn, s: Read, maker: Maker, response: Response) -> Any:
    """Last whole week's review: 201 when made now, 200 when it was already there (made
    again first when late data changed its numbers)."""
    async with tenant_session(s.ctx, maker) as session:
        row, outcome = await service.make(session, s.ctx, s.brand_id, realm=body.realm)
        assert row is not None  # noqa: S101 - create is on
        out = review_out(row)
    response.status_code = 201 if outcome == "made" else 200
    return out


@router.get("/weekly-reviews", response_model=list[WeeklyReviewOut])
async def list_reviews(
    s: Read,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=52)] = 12,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    """Newest week first."""
    async with tenant_session(s.ctx, maker) as session:
        return [review_out(r) for r in await service.listed(session, s.brand_id, limit, offset)]


@router.get("/weekly-reviews/{review_id}", response_model=WeeklyReviewOut)
async def get_review(review_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return review_out(await service.get(session, s.brand_id, review_id))


class DailyPageOut(BaseModel):
    today: date = Field(description="Today, in the brand's time zone.")
    day: date = Field(description="Yesterday: the day the numbers are for.")
    day_before: date = Field(description="The day each number is set against.")
    timezone: str
    method: str
    data_realm: str
    numbers: list[dict[str, Any]] = Field(
        description="KPIs, ad spend and orders: each with key, kind, label and its numbers "
        "for yesterday and day_before (and the change) as MetricValue envelopes. Orders' "
        "change is their value's; count_change is the number of orders'."
    )
    posts: list[dict[str, Any]] = Field(
        description="Yesterday's published posts, most seen first, each with its impressions "
        "as a MetricValue (unavailable until the platform sends them) and its first "
        "picture_version_id (null for a video or text post)."
    )
    sales_by_channel: dict[str, Any] = Field(
        description="Yesterday's orders by where the customer came from (last visit), with "
        "status, reason and limitations; sales as MetricValue envelopes."
    )
    post_sales: dict[str, Any] = Field(
        description="What each post brought in yesterday: orders whose last visit came "
        "through a tracked link made for that planned post, with posts_with_links (how many "
        "posts have such a link; the others cannot be credited)."
    )
    waiting: list[dict[str, Any]] = Field(
        description="Counted now: approvals waiting, unfinished bookings, new ideas."
    )
    actions: list[ReviewActionOut] = Field(description="At most three things to do today.")
    made_at: datetime


@router.get("/daily-page", response_model=DailyPageOut)
async def daily_page(
    s: Read, maker: Maker, realm: Literal["live", "demo"] = "live"
) -> DailyPageOut:
    """Today's morning page. Read-only: nothing is stored or audited."""
    async with tenant_session(s.ctx, maker) as session:
        found = await daily.edition(session, s.ctx, s.brand_id, realm=realm)
    return DailyPageOut.model_validate(found)
