"""One inbox (Reach idea 6): comments, WhatsApp messages, reviews and community threads that
wait for the brand, most urgent first. Reading needs ``brand.read``. The inbox only reads:
replies, decisions and dismissals use each item's own routes (comments, reviews, community
threads), so they still go through the Action Gateway as before."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.inbox import service as inbox
from mos.inbox.service import KINDS, URGENCIES
from mos.integrations import inbox_reads

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["inbox"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Kind = Literal[KINDS]  # type: ignore[valid-type]
Urgency = Literal[URGENCIES]  # type: ignore[valid-type]


class InboxItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    kind: Kind = Field(
        description="comment (on a post), message (to the WhatsApp number), review, or "
        "thread (in a community the brand watches)."
    )
    id: UUID = Field(description="The comment's, review's or thread's own id.")
    channel: str
    author: str
    title: str | None
    text: str
    at: datetime = Field(description="When the person wrote it.")
    urgency: Urgency = Field(
        description="Set in code: needs_person (a rule or a person sent it to a person), "
        "complaint, question, other."
    )
    status: str = Field(description="Its status in the module that owns it.")
    progress: Literal["none", "draft", "approval", "replying", "failed", "answered"] = Field(
        description="draft: a reply draft that passed the checks waits for approval (threads). "
        "approval: a reply waits for a person's yes in Approvals. replying: a reply is on its "
        "way and not confirmed yet. failed: the latest reply was not sent (comments and "
        "WhatsApp messages). answered: a reply was sent before it was put back to new."
    )
    answered_at: datetime | None = Field(
        None, description="answered: when the brand's newest sent reply was confirmed."
    )
    data_realm: str
    why: str | None = Field(
        description="The rule and the words that sent it to a person (comments, urgent reviews)."
    )
    rating: int | None = Field(description="Reviews: 1 to 5 stars.")
    url: str | None = Field(description="Threads: the thread on its platform.")
    suggested_reply: str | None = Field(
        description="Comments: a reply the community manager (AI) suggests for a person to edit."
    )
    contact_id: UUID | None = Field(description="WhatsApp: the brand's contact who wrote it.")
    window_closes_at: datetime | None = Field(
        description="WhatsApp: when a free-form reply stops being possible."
    )
    reply_blocked: Literal["suppressed", "opted_out"] | None = Field(
        None,
        description="WhatsApp: no reply may go to this customer (do-not-contact list, or "
        "they asked to stop).",
    )


class InboxOut(BaseModel):
    items: list[InboxItemOut]
    counts: dict[str, int] = Field(
        description="Totals of the waiting items by kind and by urgency, and in all, before any "
        "filter (not only the items listed); '<kind>:<urgency>' keys count the items of that "
        "kind and urgency. 'blocked' counts the listed WhatsApp messages nobody may answer, "
        "which the other counts leave out."
    )
    more: bool = Field(description="More items wait than this list holds.")


@router.get("/inbox", response_model=InboxOut)
async def get_inbox(
    s: Read,
    maker: Maker,
    kind: Kind | None = None,
    urgency: Urgency | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> Any:
    """Everything that waits for the brand, most urgent first, then newest: each source is
    read most urgent first, so an older urgent item is listed before newer routine ones."""
    async with tenant_session(s.ctx, maker) as session:
        found = await inbox.queue(session, s.brand_id, kind=kind, urgency=urgency, limit=limit)
    return InboxOut(
        items=[InboxItemOut.model_validate(i) for i in found.items],
        counts=found.counts,
        more=found.more,
    )


class InboxReadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    integration_account_id: UUID
    platform: str
    channel: str
    display_name: str
    resource: Literal["post_comments", "messages"] = Field(
        description="post_comments: comments on the account's posts. messages: its private "
        "messages."
    )
    status: Literal["reading", "cant_read"] = Field(
        description="reading: the newest read worked. cant_read: the platform refused it, "
        "for the reason given (a permission Meta's App Review has not granted yet, for one)."
    )
    reason: str | None = Field(description="cant_read: why, in the platform's terms.")
    checked_at: datetime = Field(description="When the newest read was tried.")


@router.get("/inbox/reads", response_model=list[InboxReadOut])
async def get_inbox_reads(s: Read, maker: Maker) -> Any:
    """Whether each account's comments and private messages can be read, and why not."""
    async with tenant_session(s.ctx, maker) as session:
        found = await inbox_reads.states(session, s.brand_id)
    return [InboxReadOut.model_validate(r) for r in found]
