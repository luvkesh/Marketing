"""First Hello: whether a brand has it on, and what it did with each comment. Reading needs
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
from mos.community.first_hello_models import ANSWER_STATUSES, HANDOFF_CODES, KINDS
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["conversations"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Kind = Literal[KINDS]  # type: ignore[valid-type]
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


class FirstHelloIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class FirstHelloAnswerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    comment_id: UUID
    channel: str
    status: AnswerStatus
    category: str
    confidence: str
    answer: str | None = Field(description="The reply's words, sent or not.")
    handoff_code: HandoffCode | None
    reason: str | None = Field(description="Why a person answers, or why nothing was sent.")
    agent_ref: str
    reply_id: UUID | None = Field(description="The reply asked of the Action Gateway, if any.")
    data_realm: str
    created_at: datetime


async def _out(session: Any, brand_id: UUID, state: first_hello.State) -> FirstHelloOut:
    today = await first_hello.today(session, brand_id)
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
        ),
        changed_by=state.changed_by,
        changed_at=state.changed_at,
    )


@router.get("/brands/{brand_id}/first-hello/{kind}", response_model=FirstHelloOut)
async def get_first_hello(kind: Kind, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await _out(session, s.brand_id, await first_hello.state(session, s.brand_id, kind))


@router.put("/brands/{brand_id}/first-hello/{kind}", response_model=FirstHelloOut)
async def set_first_hello(kind: Kind, body: FirstHelloIn, s: Manage, maker: Maker) -> Any:
    """Turn First Hello on or off. Refused while the community manager has not passed its
    evaluation for sending replies (``assistant_not_ready``). Turning it on starts it on the
    comments nobody has looked at yet; turning it off stops its replies that have not gone."""
    async with tenant_session(s.ctx, maker) as session:
        state = await first_hello.set_enabled(session, s.ctx, s.brand_id, kind, body.enabled)
        return await _out(session, s.brand_id, state)


@router.get("/brands/{brand_id}/first-hello-answers", response_model=list[FirstHelloAnswerOut])
async def list_first_hello_answers(
    s: Read, maker: Maker, comment_id: Annotated[UUID | None, Query()] = None
) -> Any:
    """What First Hello did with each comment, newest first (at most 200)."""
    async with tenant_session(s.ctx, maker) as session:
        return await first_hello.listed(session, s.brand_id, comment_id=comment_id)
