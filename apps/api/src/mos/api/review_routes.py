"""Reviews and reputation (growth backlog EG.2): reviews of the brand's business listing and
apps read by connected accounts, flags set in code, numbers per channel, and replies sent
through the Action Gateway. Reading needs ``brand.read``; dismissing a review and replying
need ``actions.execute`` (as for comment replies)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.measurement.values import MetricValue
from mos.reputation import replies
from mos.reputation import service as reviews
from mos.reputation.models import FLAGS, MAX_REPLY, REPLY_STATUSES, STATUSES
from mos.reputation.service import ChannelNumbers

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["reviews"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Respond = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Flag = Literal[FLAGS]  # type: ignore[valid-type]
Status = Literal[STATUSES]  # type: ignore[valid-type]
ReplyStatus = Literal[REPLY_STATUSES]  # type: ignore[valid-type]
IdemKey = Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")]
METHOD = "review-numbers@1"


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    integration_account_id: UUID
    sync_run_id: UUID = Field(description="The sync whose stored response first held it.")
    platform: str
    channel: str
    rating: int
    text: str
    author_name: str
    reviewed_at: datetime
    language: str | None
    reply_text: str | None
    replied_at: datetime | None
    flags: list[Flag]
    status: Status
    decided_by: UUID | None
    decided_at: datetime | None
    data_realm: str


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["new", "dismissed"]


class ReviewReplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_REPLY)
    idempotency_key: IdemKey


class ReviewReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    review_id: UUID
    channel: str
    text: str
    routine: bool = Field(description="4 or 5 stars with no complaint: may go out at L4.")
    status: ReplyStatus
    attempts: int
    action_request_id: UUID | None
    external_id: str | None
    verified_at: datetime | None
    reason: str | None
    data_realm: str
    requested_by: UUID
    requested_by_agent: str | None = Field(
        description="The agent that wrote it (First Hello on reviews), asked in its own name."
    )
    created_at: datetime


class ChannelNumbersOut(BaseModel):
    channel: str
    data_realm: str
    reviews: int
    average_rating: MetricValue
    complaint_share: MetricValue


def _value(
    key: str, value: float | None, unit: str, n: ChannelNumbers, reason: str | None
) -> MetricValue:
    return MetricValue(
        kpi=key,
        version=1,
        status="ok" if value is not None else "unavailable",
        value=None if value is None else f"{value}",
        unit=unit,
        classification="calculated" if value is not None else "unavailable",
        reason=reason,
        notes=[f"{METHOD}: from the stored reviews, per channel and realm"],
        rows=n.reviews,
        context={"channel": n.channel},
        period=(n.period_start, n.period_end),
        data_realm=n.data_realm,
    )


@router.get("/reviews", response_model=list[ReviewOut])
async def list_reviews(
    s: Read,
    maker: Maker,
    status: Status | None = None,
    flag: Flag | None = None,
    channel: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    before_at: datetime | None = None,
    before_id: UUID | None = None,
) -> Any:
    """Newest first, one page at a time: by ``offset`` (``/reviews/count`` says how many
    there are), or after the last review's ``reviewed_at`` and ``id`` given as
    ``before_at`` and ``before_id``."""
    if (before_at is None) != (before_id is None):
        raise ProblemError(
            422, "validation_failed", "give both before_at and before_id, or neither"
        )
    before = (before_at, before_id) if before_at is not None and before_id is not None else None
    async with tenant_session(s.ctx, maker) as session:
        return await reviews.listed(
            session,
            s.brand_id,
            status=status,
            flag=flag,
            channel=channel,
            limit=limit,
            offset=offset,
            before=before,
        )


class ReviewCountOut(BaseModel):
    count: int


@router.get("/reviews/count", response_model=ReviewCountOut)
async def count_reviews(
    s: Read,
    maker: Maker,
    status: Status | None = None,
    flag: Flag | None = None,
    channel: str | None = None,
) -> Any:
    """How many reviews the same filters as the list cover."""
    async with tenant_session(s.ctx, maker) as session:
        n = await reviews.counted(session, s.brand_id, status=status, flag=flag, channel=channel)
        return ReviewCountOut(count=n)


@router.get("/reviews/numbers", response_model=list[ChannelNumbersOut])
async def review_numbers(
    s: Read, maker: Maker, days: Annotated[int, Query(ge=7, le=365)] = 28
) -> Any:
    """Average rating and complaint share per channel over the last ``days``, computed from
    the stored reviews; a channel with no reviews in the period is unavailable."""
    async with tenant_session(s.ctx, maker) as session:
        found = await reviews.numbers(session, s.brand_id, days=days)
    return [
        ChannelNumbersOut(
            channel=n.channel,
            data_realm=n.data_realm,
            reviews=n.reviews,
            average_rating=_value(
                "review_average_rating", n.average_rating, "stars", n, n.unavailable_reason
            ),
            complaint_share=_value(
                "review_complaint_share", n.complaint_percent, "percent", n, n.unavailable_reason
            ),
        )
        for n in found
    ]


@router.get("/reviews/{review_id}", response_model=ReviewOut)
async def get_review(review_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await reviews.get(session, s.brand_id, review_id)


@router.post("/reviews/{review_id}/decision", response_model=ReviewOut)
async def decide_review(review_id: UUID, body: DecisionIn, s: Respond, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await reviews.decide(session, s.ctx, s.brand_id, review_id, body.status)
        await session.refresh(row)
        return row


@router.post(
    "/reviews/{review_id}/replies",
    response_model=ReviewReplyOut,
    status_code=201,
    responses={200: {"model": ReviewReplyOut, "description": "Replay of the same request."}},
)
async def reply_to_review(
    review_id: UUID, body: ReviewReplyIn, response: Response, s: Respond, maker: Maker
) -> Any:
    """Queue a person's reply. The review reply workflow asks the Action Gateway for
    ``community.review_reply`` as this person and sends it through the connector worker; it is
    ``sent`` only once the platform's read returns it."""
    async with tenant_session(s.ctx, maker) as session:
        done = await replies.request(
            session, s.ctx, s.brand_id, review_id, body.text, body.idempotency_key
        )
        await session.refresh(done.reply)
    if not done.created:
        response.status_code = 200
    return done.reply


@router.get("/review-replies", response_model=list[ReviewReplyOut])
async def list_review_replies(s: Read, maker: Maker, review_id: UUID | None = None) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await replies.listed(session, s.brand_id, review_id)


@router.get("/review-replies/{reply_id}", response_model=ReviewReplyOut)
async def get_review_reply(reply_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await replies.get(session, s.brand_id, reply_id)
