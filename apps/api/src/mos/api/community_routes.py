"""The community inbox (backlog 5.6.1, part 1): comments people left on the brand's posts,
read by the accounts' syncs, and the brand's replies (5.6.2, part 1). Reading needs
``brand.read``; deciding about a comment, replying and asking the community manager for
suggestions (5.6.1 part 2, 5.6.2 part 2) need ``actions.execute``, the permission the
Action Gateway checks for ``community.reply``. A reply is sent only through the gateway, as
the person who wrote it; the agent only suggests."""

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.community import replies, triage, whatsapp
from mos.community import service as community
from mos.community.models import (
    CATEGORIES,
    CATEGORIZED_BY,
    CONFIDENCES,
    MAX_REPLY,
    REPLY_STATUSES,
    STATUSES,
    TRIAGE_STATUSES,
    CommunityComment,
)
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["community"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Respond = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Status = Literal[STATUSES]  # type: ignore[valid-type]
Category = Literal[CATEGORIES]  # type: ignore[valid-type]
CategorizedBy = Literal[CATEGORIZED_BY]  # type: ignore[valid-type]
ReplyStatus = Literal[REPLY_STATUSES]  # type: ignore[valid-type]
TriageStatus = Literal[TRIAGE_STATUSES]  # type: ignore[valid-type]
Confidence = Literal[CONFIDENCES]  # type: ignore[valid-type]
IdemKey = Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")]


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    integration_account_id: UUID
    channel: str
    post_ref: str = Field(description="The platform's id for the post the comment is on.")
    publication_id: UUID | None = Field(description="Our publication of that post, if any.")
    platform_comment_id: str
    parent_ref: str | None = Field(description="Set for a reply to another comment.")
    author_name: str
    text: str
    commented_at: datetime
    sync_run_id: UUID = Field(description="The stored platform response it was read from.")
    data_realm: str
    category: Category | None
    categorized_by: CategorizedBy | None
    escalated_because: str | None = Field(
        description="The rule and the words that sent it to a person, if a rule did."
    )
    status: Status
    note: str | None
    decided_by: UUID | None
    decided_at: datetime | None
    triage_id: UUID | None = Field(description="The community manager's request, if it sorted it.")
    suggestion_note: str | None = Field(description="Why the agent chose the category.")
    suggestion_confidence: Confidence | None
    suggested_reply: str | None = Field(
        description="A reply the agent suggests, for a person to edit and send."
    )
    contact_id: UUID | None = Field(
        None, description="WhatsApp: the brand's contact who sent it, while they are one."
    )
    window_closes_at: datetime | None = Field(
        None,
        description="WhatsApp: when the customer service window closes (24 hours after the "
        "customer's newest message); a free-form reply goes only before then.",
    )
    reply_blocked: Literal["suppressed", "opted_out"] | None = Field(
        None,
        description="WhatsApp: set when no reply may go to this customer: their number is "
        "on the do-not-contact list (suppressed) or they asked to stop (opted_out).",
    )


async def _out(session: AsyncSession, rows: Sequence[CommunityComment]) -> list[CommentOut]:
    closes = await whatsapp.windows(session, rows)
    blocked = await replies.stopped(session, rows)
    out = []
    for row in rows:
        contact = whatsapp.contact_ref(row)
        item = CommentOut.model_validate(row)
        out.append(
            item.model_copy(
                update={
                    "contact_id": contact,
                    "window_closes_at": closes.get(row.id),
                    "reply_blocked": blocked.get(row.id),
                }
            )
        )
    return out


class CommentsWaitingOut(BaseModel):
    new: int
    escalated: int


class CommentDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Status
    category: Category | None = None
    note: str | None = Field(None, max_length=1000)


@router.get("/brands/{brand_id}/comments", response_model=list[CommentOut])
async def list_comments(
    s: Read,
    maker: Maker,
    status: Annotated[Status | None, Query()] = None,
    publication_id: UUID | None = None,
    kind: Annotated[
        Literal["comments", "messages"] | None,
        Query(description="comments, or private messages (WhatsApp, Instagram, Messenger)."),
    ] = None,
    platform: Annotated[
        Literal["instagram", "facebook"] | None,
        Query(description="That platform's comments and private messages only."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    """Escalated first, then new, then the rest; newest first within each. A page of at
    most 200 (``limit``), from ``offset``."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await community.listed(
            session,
            s.brand_id,
            status=status,
            publication_id=publication_id,
            kind=kind,
            platform=platform,
            limit=limit,
            offset=offset,
        )
        return await _out(session, rows)


@router.get("/brands/{brand_id}/comments/waiting", response_model=CommentsWaitingOut)
async def comments_waiting(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return CommentsWaitingOut(**await community.waiting(session, s.brand_id))


@router.get("/brands/{brand_id}/comments/{comment_id}", response_model=CommentOut)
async def get_comment(comment_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return (await _out(session, [await community.get(session, s.brand_id, comment_id)]))[0]


@router.post("/brands/{brand_id}/comments/{comment_id}/decision", response_model=CommentOut)
async def decide_comment(
    comment_id: UUID, body: CommentDecisionIn, s: Respond, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await community.decide(
            session,
            s.ctx,
            s.brand_id,
            comment_id,
            status=body.status,
            category=body.category,
            note=body.note,
        )
        return (await _out(session, [row]))[0]


class ReplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_REPLY)
    idempotency_key: IdemKey


class ReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    comment_id: UUID
    integration_account_id: UUID
    channel: str
    text: str
    on_escalated: bool = Field(description="The comment had been sent to a person.")
    status: ReplyStatus
    attempts: int
    action_request_id: UUID | None
    external_id: str | None = Field(description="The platform's id, once its read returned it.")
    url: str | None
    verified_at: datetime | None
    reason: str | None
    data_realm: str
    requested_by: UUID
    requested_by_agent: str | None = Field(
        default=None,
        description="Set when the WhatsApp sales assistant asked for it; requested_by is "
        "then the person who had the assistant on.",
    )
    created_at: datetime


@router.post(
    "/brands/{brand_id}/comments/{comment_id}/replies",
    response_model=ReplyOut,
    status_code=201,
    responses={200: {"model": ReplyOut, "description": "Replay of the same request."}},
)
async def reply_to_comment(
    comment_id: UUID, body: ReplyIn, response: Response, s: Respond, maker: Maker
) -> Any:
    """Queue a person's reply. The reply workflow asks the Action Gateway for
    ``community.reply`` (``whatsapp.reply`` for a WhatsApp message) as this person and sends
    it through the connector worker; it is ``sent`` only once the platform's read returns it
    (WhatsApp: once Meta accepted it). A WhatsApp reply is refused after the customer service
    window closed (409 ``window_closed``) and when the brand has no number for the customer
    (409 ``no_phone_number``)."""
    async with tenant_session(s.ctx, maker) as session:
        done = await replies.request(
            session,
            s.ctx,
            s.brand_id,
            comment_id,
            replies.ReplyIn(text=body.text, idempotency_key=body.idempotency_key),
        )
    if not done.created:
        response.status_code = 200
    return done.reply


@router.get("/brands/{brand_id}/replies", response_model=list[ReplyOut])
async def list_replies(s: Read, maker: Maker, comment_id: UUID | None = None) -> Any:
    """The brand's replies, newest first (at most 500)."""
    async with tenant_session(s.ctx, maker) as session:
        return await replies.listed(session, s.brand_id, comment_id=comment_id)


@router.get("/brands/{brand_id}/replies/{reply_id}", response_model=ReplyOut)
async def get_reply(reply_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await replies.get(session, s.brand_id, reply_id)


class TriageResultOut(BaseModel):
    comment_id: UUID
    category: Category
    confidence: Confidence
    applied: bool = Field(description="False when someone sorted the comment first.")
    reply: bool = Field(description="A reply was suggested and kept.")
    note: str | None = Field(description="Why it was not applied, or what was dropped.")


class TriageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    status: TriageStatus
    requested_by: UUID
    comment_ids: list[UUID]
    workflow_instance_id: UUID | None
    agent_execution_id: UUID | None
    results: list[TriageResultOut]
    reason: str | None
    data_realm: str
    created_at: datetime
    finished_at: datetime | None


@router.post("/brands/{brand_id}/comment-triages", response_model=TriageOut, status_code=202)
async def ask_for_triage(s: Respond, maker: Maker) -> Any:
    """Ask the community manager to sort the new comments nobody has categorized (at most
    50, newest first) and suggest replies. Escalated comments are never sent to it. The
    workflow applies its answer to the comments that are still untouched then."""
    async with tenant_session(s.ctx, maker) as session:
        return await triage.ask(session, s.ctx, s.brand_id)


@router.get("/brands/{brand_id}/comment-triages", response_model=list[TriageOut])
async def list_triages(s: Read, maker: Maker) -> Any:
    """Newest first (at most 20)."""
    async with tenant_session(s.ctx, maker) as session:
        return await triage.listed(session, s.brand_id)


@router.get("/brands/{brand_id}/comment-triages/{triage_id}", response_model=TriageOut)
async def get_triage(triage_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await triage.get(session, s.brand_id, triage_id)
