"""One inbox (Reach idea 6): comments, WhatsApp messages, reviews and community threads that
wait for the brand, most urgent first. Reading needs ``brand.read``. The inbox only reads:
replies, decisions and dismissals use each item's own routes (comments, reviews, community
threads), so they still go through the Action Gateway as before. A person may take an
Instagram or Messenger chat over (``actions.execute``), which keeps First Hello out of it."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.community import messages, replies
from mos.community.models import CommunityComment
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.inbox import service as inbox
from mos.inbox.service import KINDS, URGENCIES
from mos.integrations import inbox_reads

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["inbox"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
# Taking a chat over or handing it back decides who answers customers: those who may reply.
Respond = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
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
    platform: Annotated[
        Literal["instagram", "facebook"] | None,
        Query(description="That platform's comments and private messages only."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> Any:
    """Everything that waits for the brand, most urgent first, then newest: each source is
    read most urgent first, so an older urgent item is listed before newer routine ones."""
    async with tenant_session(s.ctx, maker) as session:
        found = await inbox.queue(
            session, s.brand_id, kind=kind, urgency=urgency, platform=platform, limit=limit
        )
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


class ChatLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID = Field(description="The customer's message (a comment id) or the brand's reply.")
    side: Literal["customer", "brand"]
    who: str = Field(description="The customer's name, or who sent the brand's reply.")
    sent_by: Literal["customer", "person", "first_hello", "assistant"] = Field(
        description="person: a teammate. first_hello / assistant: an AI, in its own name."
    )
    text: str
    at: datetime
    status: str = Field(description="The message's or the reply's status.")
    unsent: bool = Field(description="The customer unsent it: its words were deleted.")
    holding: bool = Field(
        description="First Hello's holding message: it told the customer a person will "
        "reply, and the message still waits for that person."
    )


class ChatOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    channel: str
    account_name: str
    author: str
    data_realm: str
    window_closes_at: datetime | None = Field(
        description="Instagram and Messenger: when Meta's 24-hour window to answer closes "
        "(24 hours after the customer's newest message)."
    )
    lines: list[ChatLineOut]
    taken_over_by: str | None = Field(
        description="Instagram and Messenger: the teammate who took the chat over. No "
        "automatic reply goes in it until it is handed back."
    )
    taken_over_at: datetime | None


@router.get("/inbox/chats/{comment_id}", response_model=ChatOut)
async def get_inbox_chat(s: Read, maker: Maker, comment_id: UUID) -> Any:
    """The whole private chat a message is in, oldest first, with who sent each reply."""
    async with tenant_session(s.ctx, maker) as session:
        return ChatOut.model_validate(await messages.chat(session, s.brand_id, comment_id))


class TakeOverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    taken_over: bool = Field(
        description="true: you answer this chat, and First Hello stays out of it (its "
        "replies there that have not gone never go). false: hand it back to First Hello."
    )


@router.put("/inbox/chats/{comment_id}/take-over", response_model=ChatOut)
async def take_over_chat(s: Respond, maker: Maker, comment_id: UUID, body: TakeOverIn) -> Any:
    """Take an Instagram or Messenger chat over, or hand it back. Replying to a chat takes it
    over too."""
    async with tenant_session(s.ctx, maker) as session:
        comment = await session.get(CommunityComment, comment_id)
        if comment is None or comment.brand_id != s.brand_id:
            raise not_found("private message")
        await replies.take_over(session, s.ctx, comment, on=body.taken_over)
        return ChatOut.model_validate(await messages.chat(session, s.brand_id, comment_id))
