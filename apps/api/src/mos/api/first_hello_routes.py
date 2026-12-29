"""First Hello: whether a brand has it on for comments or reviews, and what it did with each
one (reviews: ``mos.reputation.first_hello``). Reading needs
``brand.read``; turning it on or off needs ``actions.execute``, like sending a reply. Nothing
here sends anything: what First Hello may send without a person is the brand's autonomy level
for comment replies on each channel."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.community import first_hello
from mos.community.first_hello_models import ANSWER_STATUSES, HANDOFF_CODES
from mos.core.db import tenant_session
from mos.measurement.values import MetricValue
from mos.reputation import first_hello as review_hello

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["conversations"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
# Private messages are switched per platform (``/first-hello/switches/...``) and their
# answers are listed with the comments'.
Kind = Literal["comments", "reviews"]
AnswerStatus = Literal[ANSWER_STATUSES]  # type: ignore[valid-type]
HandoffCode = Literal[HANDOFF_CODES]  # type: ignore[valid-type]


class FirstHelloChannelOut(BaseModel):
    channel: str
    level: int = Field(description="The brand's autonomy level for comment replies (1 to 5).")
    sends_alone: bool = Field(
        description="At this level a routine reply goes out without a person."
    )


class FirstHelloTodayOut(BaseModel):
    replied: int = Field(description="Replies asked of the Action Gateway in the last 24 hours.")
    suggested: int = Field(description="Replies kept as suggestions (level 1).")
    handed_off: int = Field(description="Comments handed to a person.")
    skipped: int = Field(description="Comments left alone (spam, nothing to answer).")
    median_reply_seconds: MetricValue = Field(
        description="The median time, in seconds, from a comment to First Hello's reply "
        "confirmed by the platform, over the replies confirmed in the last 24 hours. It "
        "includes the wait for the account's next read of its comments. Unavailable when "
        "none was sent."
    )


class FirstHelloSwitchOut(BaseModel):
    platform: Literal["instagram", "facebook"]
    kind: Literal["comments", "messages"]
    enabled: bool = Field(description="First Hello answers this platform's comments or messages.")
    own: bool = Field(
        description="The platform has its own switch. Without one, its comments follow the "
        "switch for all comments, and its private messages are off."
    )
    ready: bool = Field(
        description="The community manager passed its evaluation for these replies; the "
        "switch cannot be turned on before."
    )
    changed_by: UUID | None
    changed_at: datetime | None


class FirstHelloOut(BaseModel):
    kind: Kind
    enabled: bool
    ready: bool = Field(
        description="The community manager passed its evaluation for sending replies; "
        "First Hello cannot be turned on before."
    )
    channels: list[FirstHelloChannelOut] = Field(
        description="The brand's connected channels that take comment replies."
    )
    today: FirstHelloTodayOut
    changed_by: UUID | None
    changed_at: datetime | None
    switches: list[FirstHelloSwitchOut] = Field(
        default_factory=list,
        description="Comments only: Instagram and Facebook, comments and private messages.",
    )
    assistant_name: str | None = Field(
        default=None,
        description="The name the brand gives its assistant, said when it tells a customer "
        'they are talking to an automated assistant (none: "the automated assistant").',
    )


class FirstHelloIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class FirstHelloAnswerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    comment_id: UUID | None = Field(description="The comment it answered (comments).")
    review_id: UUID | None = Field(description="The review it answered (reviews).")
    channel: str
    status: AnswerStatus
    category: str
    confidence: str
    text: str = Field(description="The comment's words, or the review's stars and words.")
    post_text: str | None = Field(
        description="The copy of the brand's post the comment is on, when we published it "
        "(none for a review)."
    )
    answer: str | None = Field(description="The reply's words, sent or not.")
    handoff_code: HandoffCode | None
    reason: str | None = Field(description="Why a person answers, or why nothing was sent.")
    agent_ref: str
    reply_id: UUID | None = Field(description="The comment reply asked of the gateway, if any.")
    review_reply_id: UUID | None = Field(
        description="The review reply asked of the Action Gateway, if any."
    )
    replied_in_seconds: int | None = Field(
        description="Seconds from the comment to the reply confirmed by the platform (with "
        "the wait for the next read of the comments); null until it was sent."
    )
    data_realm: str
    created_at: datetime


SPEED_KPI = "first_hello_median_reply_seconds"
NO_SPEED = "No First Hello reply was confirmed sent in the last 24 hours."


def _speed(speed: first_hello.Speed) -> MetricValue:
    """Calculated here from the stored comment and reply times (constraint 6: none sent is
    unavailable, never zero)."""
    if speed.median_seconds is None:
        return MetricValue(
            kpi=SPEED_KPI,
            version=1,
            status="unavailable",
            value=None,
            unit="seconds",
            classification="unavailable",
            reason=NO_SPEED,
        )
    return MetricValue(
        kpi=SPEED_KPI,
        version=1,
        status="ok",
        value=str(speed.median_seconds),
        unit="seconds",
        classification="calculated",
        notes=["Includes the wait for the account's next read of its comments."],
        inputs={"replies": str(speed.replies)},
        rows=speed.replies,
        data_realm=speed.data_realm,
    )


async def _out(session: Any, brand_id: UUID, state: first_hello.State) -> FirstHelloOut:
    speed = await review_hello.speed(session, brand_id) if state.kind == review_hello.KIND else None
    today = await first_hello.today(session, brand_id, state.kind, speed=speed)
    return FirstHelloOut(
        kind=state.kind,
        enabled=state.enabled,
        ready=state.ready,
        channels=[
            FirstHelloChannelOut(channel=c.channel, level=c.level, sends_alone=c.sends_alone)
            for c in state.channels
        ],
        today=FirstHelloTodayOut(
            replied=today.replied,
            suggested=today.suggested,
            handed_off=today.handed_off,
            skipped=today.skipped,
            median_reply_seconds=_speed(today.speed),
        ),
        changed_by=state.changed_by,
        changed_at=state.changed_at,
        switches=[
            FirstHelloSwitchOut(
                platform=w.platform,
                kind=w.kind,
                enabled=w.enabled,
                own=w.own,
                ready=w.ready,
                changed_by=w.changed_by,
                changed_at=w.changed_at,
            )
            for w in state.switches
        ],
        assistant_name=state.assistant_name,
    )


class AssistantNameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(
        default=None, max_length=200, description='Empty or null: "the automated assistant".'
    )


class AssistantNameOut(BaseModel):
    assistant_name: str | None


@router.put(
    "/brands/{brand_id}/first-hello/switches/{platform}/{kind}", response_model=FirstHelloOut
)
async def set_first_hello_switch(
    platform: Literal["instagram", "facebook"],
    kind: Literal["comments", "messages"],
    body: FirstHelloIn,
    s: Manage,
    maker: Maker,
) -> Any:
    """Turn First Hello on or off for one platform's comments or private messages. A
    platform's comment switch wins over the switch for all comments; private messages are
    off until a person turns them on. Refused while the community manager has not passed its
    evaluation for these replies (``assistant_not_ready``). Turning one off stops its
    replies that have not gone."""
    async with tenant_session(s.ctx, maker) as session:
        state = await first_hello.set_switch(
            session, s.ctx, s.brand_id, platform, kind, body.enabled
        )
        return await _out(session, s.brand_id, state)


@router.put("/brands/{brand_id}/first-hello-assistant-name", response_model=AssistantNameOut)
async def name_first_hello_assistant(body: AssistantNameIn, s: Manage, maker: Maker) -> Any:
    """Name the brand's assistant (at most 40 characters, no numbers or links)."""
    async with tenant_session(s.ctx, maker) as session:
        name = await first_hello.name_assistant(session, s.ctx, s.brand_id, body.name)
        return AssistantNameOut(assistant_name=name)


@router.get("/brands/{brand_id}/first-hello/{kind}", response_model=FirstHelloOut)
async def get_first_hello(kind: Kind, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        state = (
            await review_hello.state(session, s.brand_id)
            if kind == review_hello.KIND
            else await first_hello.state(session, s.brand_id, kind)
        )
        return await _out(session, s.brand_id, state)


@router.put("/brands/{brand_id}/first-hello/{kind}", response_model=FirstHelloOut)
async def set_first_hello(kind: Kind, body: FirstHelloIn, s: Manage, maker: Maker) -> Any:
    """Turn First Hello on or off. Refused while the community manager has not passed its
    evaluation for sending replies (``assistant_not_ready``). Turning it on starts it on the
    comments nobody has looked at yet (or the 4 and 5 star reviews waiting for a reply);
    turning it off stops its replies that have not gone."""
    async with tenant_session(s.ctx, maker) as session:
        state = (
            await review_hello.set_enabled(session, s.ctx, s.brand_id, body.enabled)
            if kind == review_hello.KIND
            else await first_hello.set_enabled(session, s.ctx, s.brand_id, kind, body.enabled)
        )
        return await _out(session, s.brand_id, state)


@router.get("/brands/{brand_id}/first-hello-answers", response_model=list[FirstHelloAnswerOut])
async def list_first_hello_answers(
    s: Read,
    maker: Maker,
    comment_id: Annotated[UUID | None, Query()] = None,
    kind: Annotated[Kind, Query()] = "comments",
) -> Any:
    """What First Hello did with each comment (or, ``kind=reviews``, each review), newest
    first (at most 200), with its words and how long the reply took."""
    async with tenant_session(s.ctx, maker) as session:
        answers = await first_hello.listed(session, s.brand_id, comment_id=comment_id, kind=kind)
        found = (
            await review_hello.details(session, answers)
            if kind == review_hello.KIND
            else await first_hello.details(session, answers)
        )
        out: list[FirstHelloAnswerOut] = []
        for answer in answers:
            detail = found.get(answer.id)
            if detail is None:
                continue
            out.append(
                FirstHelloAnswerOut.model_validate(
                    {
                        **{f: getattr(answer, f) for f in _ANSWER_FIELDS},
                        "text": detail.text,
                        "post_text": detail.post_text,
                        "replied_in_seconds": detail.replied_in_seconds,
                    }
                )
            )
        return out


_ANSWER_FIELDS = (
    "id",
    "comment_id",
    "review_id",
    "channel",
    "status",
    "category",
    "confidence",
    "answer",
    "handoff_code",
    "reason",
    "agent_ref",
    "reply_id",
    "review_reply_id",
    "data_realm",
    "created_at",
)
