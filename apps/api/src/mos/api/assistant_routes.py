"""The assistant: a person's chat with the AI about one brand. Any member who can see the
brand may use it (``brand.read``); each conversation is the caller's own, and nobody else
reads it (404). Posting a message answers ``202``: the reply is pending until the
``AssistantTurn`` workflow records it; poll the conversation. The assistant never acts: its
destination is a page to open and its proposals wait for the person to confirm them, which
runs one as that person, once, with the permission it needs checked then."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from mos.agents.contracts import ScreenItem
from mos.api.deps import BrandScope, Maker, RecentSignIn, brand_scope
from mos.assistant import api as assistant
from mos.assistant.models import AssistantConversation, AssistantMessage
from mos.core.config import get_settings
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}/assistant", tags=["assistant"])
Member = Annotated[BrandScope, Depends(brand_scope("brand.read"))]


class ConversationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(
        default=None,
        max_length=assistant.MAX_TITLE,
        description="Otherwise the first message names it.",
    )


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    brand_id: UUID
    title: str
    data_realm: str = Field(description="demo: the organization's data is simulated.")
    created_at: datetime
    last_message_at: datetime | None


class DestinationOut(BaseModel):
    key: str = Field(description="A page of the app, as in the navigation.")
    record_id: str | None
    path: str = Field(description="Under /o/{org}/b/{brand}/.")
    prefill: dict[str, Any] | None = Field(
        default=None, description="For a setting the person changes on its page."
    )


class ResultOut(BaseModel):
    kind: str = Field(description="What the request made, such as research_question.")
    id: str | None
    path: str | None = Field(
        description="The page that shows it, under /o/{org}/b/{brand}/; None when no page "
        "shows it yet (a scheduled task: ask the assistant about it)."
    )


class ProposalOut(BaseModel):
    index: int
    action: str
    args: dict[str, Any]
    permission: str = Field(description="What the person needs to confirm it.")
    summary: str = Field(description="What will happen, written in code from the args.")
    status: Literal["proposed", "confirmed", "failed"] = Field(
        description="proposed: waits for the person; confirmed: it ran; failed: it was refused."
    )
    expires_at: datetime | None = Field(
        default=None, description="While proposed: confirm it before this time."
    )
    result: ResultOut | None = None
    failure: str | None = Field(default=None, description="Why it failed, as a code.")
    result_text: str | None = Field(default=None, description="What happened, in a sentence.")
    decided_at: datetime | None = None


class HighlightOut(BaseModel):
    ref: str = Field(description="The element's reference in the screen the message sent.")
    kind: str
    text: str = Field(description="The element's name on the page.")


class DroppedOut(BaseModel):
    kind: Literal["destination", "proposal", "source_ref", "highlight"]
    key: str
    reason: str


class MessageOut(BaseModel):
    id: UUID
    role: Literal["person", "assistant"]
    status: Literal["sent", "pending", "answered", "held", "failed"]
    text: str | None = Field(description="None while pending.")
    reason: str | None = Field(description="Why a reply was held or failed.")
    page: str | None = Field(description="The page the person was on.")
    reply_to_id: UUID | None
    destination: DestinationOut | None
    highlight: HighlightOut | None = Field(
        default=None, description="Replies: the element of the person's screen to point at."
    )
    proposals: list[ProposalOut]
    dropped: list[DroppedOut] = Field(description="What the checks took out of the reply.")
    source_refs: list[str]
    created_at: datetime
    finished_at: datetime | None


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut]
    ai_ready: bool = Field(
        default=True,
        description="False: this deployment has no AI model set up, so messages are refused.",
    )


# A page path of the app, such as budgets or website/<site id>.
PAGE = r"^[a-z0-9][a-z0-9/_.-]*$"

PagePath = Annotated[str, StringConstraints(max_length=assistant.MAX_PAGE, pattern=PAGE)]


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=assistant.MAX_TEXT)
    page: str | None = Field(
        default=None,
        max_length=assistant.MAX_PAGE,
        pattern=PAGE,
        description="The page path the person is on, such as budgets or website/<site id>.",
    )
    screen: list[ScreenItem] = Field(
        default_factory=list,
        max_length=assistant.MAX_SCREEN,
        description="The outline of the person's page: headings, buttons, links, tabs and "
        "field labels, each with a reference the app gave it; never what is typed in a field.",
    )
    recent_pages: list[
        Annotated[str, StringConstraints(max_length=assistant.MAX_PAGE, pattern=PAGE)]
    ] = Field(
        default_factory=list,
        max_length=assistant.MAX_RECENT,
        description="The pages the person opened before this one in the same tab, newest first.",
    )


class PostedOut(BaseModel):
    message: MessageOut
    reply: MessageOut = Field(description="Pending; poll the conversation for the answer.")


def _conversation(row: AssistantConversation) -> ConversationOut:
    return ConversationOut.model_validate(row)


def _message(row: AssistantMessage) -> MessageOut:
    ends = assistant.expires_at(row)
    return MessageOut.model_validate(
        {
            **{k: getattr(row, k) for k in MessageOut.model_fields if hasattr(row, k)},
            "destination": row.destination,
            "highlight": row.highlight,
            "proposals": [
                {**p, "expires_at": ends if p["status"] == "proposed" else None}
                for p in row.proposals
            ],
            "dropped": row.dropped,
            "source_refs": row.source_refs,
        }
    )


@router.post("/conversations", response_model=ConversationOut, status_code=201)
async def start_conversation(body: ConversationIn, s: Member, maker: Maker) -> ConversationOut:
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        row = await assistant.start(session, s.ctx, s.brand_id, title=body.title)
        await session.refresh(row)
        return _conversation(row)


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    s: Member,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=assistant.MAX_LISTED)] = 20,
    before: Annotated[
        UUID | None,
        Query(description="The last conversation already shown: the next page follows it."),
    ] = None,
) -> list[ConversationOut]:
    """The caller's own, latest message first, a page at a time (``before``: 404 when it is
    not one of the caller's conversations about this brand)."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await assistant.mine(session, s.ctx, s.brand_id, limit=limit, before=before)
        return [_conversation(r) for r in rows]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
async def get_conversation(conversation_id: UUID, s: Member, maker: Maker) -> ConversationDetailOut:
    """A reply that waited longer than ``STALE_TURN`` without a turn taking it up is failed
    here (``turn_not_started``), so the person may write again."""
    async with tenant_session(s.ctx, maker) as session:
        row = await assistant.get(session, s.ctx, s.brand_id, conversation_id)
        await assistant.release_stale(session, s.ctx, row, now=datetime.now(UTC))
        found = await assistant.messages(session, s.ctx, row)
        return ConversationDetailOut(
            **_conversation(row).model_dump(),
            messages=[_message(m) for m in found],
            ai_ready=assistant.ai_ready(get_settings()),
        )


@router.post("/conversations/{conversation_id}/messages", response_model=PostedOut, status_code=202)
async def post_message(
    conversation_id: UUID, body: MessageIn, s: Member, maker: Maker
) -> PostedOut:
    """409 ``ai_not_set_up`` when no AI model is set up here, 409 ``turn_in_progress``
    while the last message waits for its answer (one waiting longer than ``STALE_TURN`` is
    failed first), 409 ``conversation_full``, 429 ``daily_limit``."""
    async with tenant_session(s.ctx, maker) as session:
        posted = await assistant.post(
            session,
            s.ctx,
            s.brand_id,
            conversation_id,
            text=body.text,
            page=body.page,
            screen=body.screen,
            recent=body.recent_pages,
            now=datetime.now(UTC),
            ready=assistant.ai_ready(get_settings()),
        )
        await session.refresh(posted.message)
        await session.refresh(posted.reply)
        return PostedOut(message=_message(posted.message), reply=_message(posted.reply))


@router.post(
    "/messages/{message_id}/proposals/{index}/confirm",
    response_model=MessageOut,
    responses={
        401: {"description": "A settings change needs a recent sign-in code (step-up)."},
        403: {"description": "The person lacks the request's permission now."},
    },
)
async def confirm_proposal(
    message_id: UUID,
    index: Annotated[int, Path(ge=0, le=10)],
    s: Member,
    maker: Maker,
    sign_in: RecentSignIn,
) -> MessageOut:
    """Runs one proposed request of the caller's reply as the caller, once. The reply comes
    back with the result on the proposal (``confirmed`` with where to see it, or ``failed``
    saying why). 409 ``proposal_used``, 409 ``proposal_expired`` (ask again). A settings
    change that gives the AI more room answers 401 ``insufficient_user_authentication``
    until the person has signed in with their second factor recently; it then waits."""
    async with tenant_session(s.ctx, maker) as session:
        row = await assistant.confirm(
            session, s.ctx, s.brand_id, message_id, index, now=datetime.now(UTC),
            sign_in=sign_in.require,
        )  # fmt: skip
        await session.refresh(row)
        return _message(row)
