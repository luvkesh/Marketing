"""The assistant's public interface: one person's conversations about one brand, and the
turns that answer them.

A person starts a conversation and writes; posting stores their message and a pending reply
and emits ``assistant.turn_requested``, which starts the ``AssistantTurn`` workflow
(``mos.orchestration.assistant_turn``). The workflow runs ``d0.assistant`` with read-only
tools and records its answer here with ``answer``, ``hold`` or ``fail``. Nothing the
assistant says acts: a destination is a page to open and a proposal waits for the person to
confirm it (checked against ``destinations`` and ``actions`` before it is stored).

A proposal runs only when its person confirms it (``confirm``), once, within
``PROPOSAL_TTL`` of the reply: as that person, with their permissions at that moment, through
the owning module's public function (``executors``). Settings that need the second sign-in
are never proposals (they are links to their page). Proposals about scheduled tasks are
checked against the brand's tasks and time zone (``known_for``), read when the reply is
recorded.

A conversation is private to its person. Every read filters by the caller's user id, on top
of the organization's row-level security: another member of the same organization gets
404, as another organization does. Audit events name what was written, never message text.

A reply nobody started within ``STALE_TURN`` (the outbox relay or the worker was down, or
the start was lost) is failed by the next read or post of its conversation
(``release_stale``), so the person sees why and may write again; a turn that is running
holds its reply's row lock and is skipped. ``ai_ready`` tells whether this deployment has a
model to answer with at all; without one a message is refused with 409 ``ai_not_set_up``.

Limits: one turn at a time per conversation, ``MAX_MESSAGES`` messages per conversation and
``MAX_TURNS_PER_DAY`` messages per person per UTC day; the model's cost per turn is limited
by the agent definition.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import (
    AssistantArgument,
    AssistantOffer,
    AssistantPage,
    AssistantReply,
    AssistantReplyV2,
    AssistantTurn,
    AssistantTurnRequest,
    AssistantTurnRequestV2,
    ScreenItem,
)
from mos.assistant import actions, destinations, executors
from mos.assistant.models import AssistantConversation, AssistantMessage
from mos.audit import service as audit
from mos.core.config import Settings
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, forbidden, not_found
from mos.governance import service as governance
from mos.iam import step_up
from mos.objectives import service as objectives
from mos.outbox import service as outbox
from mos.planning import calendar
from mos.research import service as research
from mos.scheduled_tasks import api as schedules
from mos.tenancy.models import Brand, Organization
from mos.website import sites

AGENT: Final = "d0.assistant"
TURN_REQUESTED: Final = "assistant.turn_requested"
MAX_TEXT: Final = 2_000
MAX_TITLE: Final = 120
# A title made from the first message is this long at most.
AUTO_TITLE: Final = 80
DEFAULT_TITLE: Final = "New conversation"
MAX_MESSAGES: Final = 200
MAX_TURNS_PER_DAY: Final = 100
# Earlier messages the assistant reads with each new one.
HISTORY: Final = 8
MAX_LISTED: Final = 50
MAX_PAGE: Final = 200
# What a person's message may carry of their screen (``assistant.turn_request@2``): at most
# this many elements of the page, and this many pages opened before it in the same tab.
MAX_SCREEN: Final = 80
# The input contract of an assistant that reads the person's screen.
SCREEN_CONTRACT: Final = "assistant.turn_request@2"
MAX_RECENT: Final = 5
# A proposal may be confirmed this long after its reply; then the person asks again.
PROPOSAL_TTL: Final = timedelta(minutes=30)

# A pending reply that no turn has taken up after this long is failed (``release_stale``).
# Longer than one turn's attempt (the AssistantTurn activity's start-to-close timeout is
# 10 minutes); a running turn keeps its reply locked, so it is never released mid-way.
STALE_TURN: Final = timedelta(minutes=15)
NOT_STARTED: Final = "turn_not_started"

# Why a reply is held or failed, with the sentence the person sees (never model text).
HELD_NUMBER: Final = "unchecked_number"
_HELD: Final = "My answer had a number I could not check against your data, so I did not show it."
# A held reply that keeps a checked page or request (``hold``).
HELD_KEPT: Final = (
    f"{_HELD} What I suggested is below: it was checked, and nothing is done until you confirm it."
)
PLAIN: Final[dict[str, str]] = {
    HELD_NUMBER: f"{_HELD} Please ask again, naming the page or the result you mean.",
    "assistant_off": (
        "The assistant is not switched on yet: it has to pass its tests before it can answer."
    ),
    "not_a_member": "You are no longer a member here, so the assistant cannot answer you.",
    "no_brand_access": "You no longer have access to this brand, so the assistant cannot answer.",
    "model_unavailable": "The AI could not be reached just now. Please try again in a few minutes.",
    "quota_used": (
        "This month's AI spending limit is used up. An owner can raise it on the Costs page."
    ),
    "no_answer": "I could not put an answer together. Please ask again in other words.",
    "turn_failed": "Something went wrong while answering. Please try again.",
    NOT_STARTED: (
        "The assistant did not get to your message in time, so it stopped waiting. "
        "Please send it again."
    ),
    "credits_exhausted": "There are not enough credits left to answer. See Plan and usage.",
}


def ai_ready(settings: Settings) -> bool:
    """Whether this deployment has a model to answer with: the practice model of local and
    test runs, or Claude with its key set."""
    return settings.model_gateway == "fake" or settings.anthropic_api_key is not None


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "the assistant talks with people only")
    return ctx.user_id


async def _realm(session: AsyncSession, ctx: OrgContext) -> str:
    org = await session.get(Organization, ctx.org_id)
    if org is None:
        raise not_found("organization")
    return org.data_realm


def _title(text: str) -> str:
    words = " ".join(text.split())
    if len(words) <= AUTO_TITLE:
        return words
    return words[: AUTO_TITLE - 1].rstrip() + "\u2026"


# --- the person's side ----------------------------------------------------------------------


async def start(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, title: str | None = None
) -> AssistantConversation:
    who = _person(ctx)
    named = " ".join((title or "").split())[:MAX_TITLE] or DEFAULT_TITLE
    row = AssistantConversation(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        user_id=who,
        title=named,
        data_realm=await _realm(session, ctx),
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "assistant.conversation_created",
        "assistant_conversation",
        row.id,
        {"brand_id": str(brand_id)},
    )
    return row


def _last_said() -> Any:
    return func.coalesce(AssistantConversation.last_message_at, AssistantConversation.created_at)


async def mine(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    limit: int = MAX_LISTED,
    before: UUID | None = None,
) -> list[AssistantConversation]:
    """The caller's conversations about the brand, latest message first. ``before``: one of
    them, the last one already shown: the page goes on with those listed after it (404 for
    anyone else's)."""
    who = _person(ctx)
    query = select(AssistantConversation).where(
        AssistantConversation.user_id == who, AssistantConversation.brand_id == brand_id
    )
    if before is not None:
        after = await get(session, ctx, brand_id, before)
        said = after.last_message_at or after.created_at
        query = query.where(
            sa.tuple_(_last_said(), AssistantConversation.id)
            < sa.tuple_(sa.literal(said, sa.DateTime(timezone=True)), after.id)
        )
    rows = await session.scalars(
        query.order_by(_last_said().desc(), AssistantConversation.id.desc()).limit(
            min(limit, MAX_LISTED)
        )
    )
    return list(rows)


async def get(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    conversation_id: UUID,
    *,
    lock: bool = False,
) -> AssistantConversation:
    """One of the caller's conversations; 404 for anyone else's."""
    who = _person(ctx)
    query = select(AssistantConversation).where(
        AssistantConversation.id == conversation_id,
        AssistantConversation.user_id == who,
        AssistantConversation.brand_id == brand_id,
    )
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise not_found("conversation")
    return row


# A message and the reply waiting for it are written at the same moment, and two UUIDv7 ids
# made in the same millisecond are in no particular order: a reply comes after its message.
_IN_ORDER: Final = (
    AssistantMessage.created_at,
    AssistantMessage.reply_to_id.is_not(None),
    AssistantMessage.id,
)


async def messages(
    session: AsyncSession, ctx: OrgContext, conversation: AssistantConversation
) -> list[AssistantMessage]:
    """Oldest first. ``conversation`` comes from ``get`` (the caller's own)."""
    if conversation.user_id != _person(ctx):
        raise not_found("conversation")
    rows = await session.scalars(
        select(AssistantMessage)
        .where(AssistantMessage.conversation_id == conversation.id)
        .order_by(*_IN_ORDER)
    )
    return list(rows)


async def release_stale(
    session: AsyncSession, ctx: OrgContext, conversation: AssistantConversation, *, now: datetime
) -> int:
    """Fails the conversation's replies still pending ``STALE_TURN`` after they were asked
    for, with ``turn_not_started``, so the person may write again. A reply whose turn is
    running is locked by it and left alone. ``conversation`` comes from ``get``."""
    if conversation.user_id != _person(ctx):
        raise not_found("conversation")
    stale = list(
        await session.scalars(
            select(AssistantMessage)
            .where(
                AssistantMessage.conversation_id == conversation.id,
                AssistantMessage.status == "pending",
                AssistantMessage.created_at <= now - STALE_TURN,
            )
            .with_for_update(skip_locked=True)
        )
    )
    for row in stale:
        await _fail_row(session, ctx, conversation, row, NOT_STARTED, execution_id=None, now=now)
    return len(stale)


@dataclass(frozen=True)
class Posted:
    message: AssistantMessage
    reply: AssistantMessage


async def post(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    conversation_id: UUID,
    *,
    text: str,
    page: str | None,
    now: datetime,
    ready: bool = True,
    screen: Sequence[ScreenItem] = (),
    recent: Sequence[str] = (),
) -> Posted:
    """Stores the person's message and a pending reply, and asks for the turn. 409
    ``ai_not_set_up`` when ``ready`` is false (see ``ai_ready``), 409
    ``turn_in_progress`` while the last message waits for its reply (a reply waiting longer
    than ``STALE_TURN`` is failed first, see ``release_stale``), 409
    ``conversation_full`` past ``MAX_MESSAGES``, 429 ``daily_limit`` past
    ``MAX_TURNS_PER_DAY`` messages today."""
    who = _person(ctx)
    body = text.strip()
    if not 1 <= len(body) <= MAX_TEXT:
        raise ProblemError(422, "validation_failed", f"a message has 1 to {MAX_TEXT} characters")
    conversation = await get(session, ctx, brand_id, conversation_id, lock=True)
    if not ready:
        raise ProblemError(409, "ai_not_set_up", "the AI is not set up here yet")
    await release_stale(session, ctx, conversation, now=now)
    counts = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(AssistantMessage.status == "pending"),
            ).where(AssistantMessage.conversation_id == conversation.id)
        )
    ).one()
    if counts[1]:
        raise ProblemError(409, "turn_in_progress", "wait for the answer to your last message")
    if counts[0] + 2 > MAX_MESSAGES:
        raise ProblemError(409, "conversation_full", "this conversation is full; start a new one")
    day = datetime(now.year, now.month, now.day, tzinfo=UTC)
    today = await session.scalar(
        select(func.count())
        .select_from(AssistantMessage)
        .where(
            AssistantMessage.user_id == who,
            AssistantMessage.role == "person",
            AssistantMessage.created_at >= day,
        )
    )
    if (today or 0) >= MAX_TURNS_PER_DAY:
        raise ProblemError(
            429, "daily_limit", f"at most {MAX_TURNS_PER_DAY} messages a day; try tomorrow"
        )
    asked = AssistantMessage(
        organization_id=ctx.org_id,
        conversation_id=conversation.id,
        user_id=who,
        role="person",
        status="sent",
        text=body,
        page=(page or None) and page[:MAX_PAGE],
        screen=_screen(screen, recent),
        proposals=[],
        dropped=[],
        source_refs=[],
        created_at=now,
    )
    session.add(asked)
    await session.flush()
    reply = AssistantMessage(
        organization_id=ctx.org_id,
        conversation_id=conversation.id,
        user_id=who,
        role="assistant",
        status="pending",
        reply_to_id=asked.id,
        proposals=[],
        dropped=[],
        source_refs=[],
        created_at=now,
    )
    session.add(reply)
    try:
        await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "turn_in_progress", "wait for the answer to your last message"
        ) from None
    if conversation.title == DEFAULT_TITLE and counts[0] == 0:
        conversation.title = _title(body)
    conversation.last_message_at = now
    data = {"conversation_id": str(conversation.id), "brand_id": str(brand_id)}
    await audit.record(
        session, ctx, "assistant.message_posted", "assistant_message", asked.id, data
    )
    await outbox.emit(
        session, ctx, TURN_REQUESTED, "assistant_message", reply.id, data, brand_id=brand_id
    )
    return Posted(asked, reply)


# --- the turn's side (the AssistantTurn workflow, as the system) ---------------------------


@dataclass(frozen=True)
class Turn:
    conversation: AssistantConversation
    asked: AssistantMessage
    reply: AssistantMessage
    # Earlier messages, oldest first (at most ``HISTORY``).
    history: list[AssistantMessage]


async def pending_turn(session: AsyncSession, reply_id: UUID) -> Turn | None:
    """The turn a pending reply waits for, locked; None once it is answered, held or
    failed (a repeated step)."""
    reply = await session.scalar(
        select(AssistantMessage).where(AssistantMessage.id == reply_id).with_for_update()
    )
    if reply is None:
        raise not_found("message")
    if reply.status != "pending" or reply.reply_to_id is None:
        return None
    conversation = await session.get(AssistantConversation, reply.conversation_id)
    asked = await session.get(AssistantMessage, reply.reply_to_id)
    if conversation is None or asked is None:
        raise not_found("message")
    earlier = await session.scalars(
        select(AssistantMessage)
        .where(
            AssistantMessage.conversation_id == conversation.id,
            AssistantMessage.created_at < asked.created_at,
            AssistantMessage.text.is_not(None),
        )
        .order_by(*(column.desc() for column in _IN_ORDER))
        .limit(HISTORY)
    )
    return Turn(conversation, asked, reply, list(reversed(list(earlier))))


def _screen(items: Sequence[ScreenItem], recent: Sequence[str]) -> dict[str, Any] | None:
    """What is kept of the person's screen: the elements (the first of each reference) and
    the pages opened before, as the browser sent them; None when it sent neither."""
    kept: dict[str, dict[str, Any]] = {}
    for item in items[:MAX_SCREEN]:
        kept.setdefault(item.ref, item.model_dump())
    pages = [p[:MAX_PAGE] for p in dict.fromkeys(recent) if p][:MAX_RECENT]
    if not kept and not pages:
        return None
    return {"items": list(kept.values()), "recent": pages}


def turn_request(
    turn: Turn,
    *,
    role: str,
    permissions: frozenset[str],
    brand_name: str,
    today: date,
    version: int | None = None,
    screen: bool = False,
) -> AssistantTurnRequest:
    """The agent's input: the message, the page the person is on, the last turns, and the
    pages and offers their role allows, from the catalogues in code (the offers the active
    assistant ``version`` knows). ``screen``: the agent reads ``assistant.turn_request@2``,
    so the request also carries the outline of the person's page and their last pages."""
    assert turn.asked.text is not None  # noqa: S101 (person_has_text)
    request = AssistantTurnRequest(
        message=turn.asked.text,
        page=turn.asked.page,
        history=[
            AssistantTurn(role="person" if m.role == "person" else "assistant", text=m.text)
            for m in turn.history
            if m.text
        ],
        role=role,
        brand_name=brand_name[:200],
        today=today,
        pages=[
            AssistantPage(key=d.key, description=d.description, record=d.record_path is not None)
            for d in destinations.for_permissions(permissions)
        ],
        actions=[
            AssistantOffer(
                key=a.key,
                description=a.description,
                arguments=[AssistantArgument(name=n, takes=t) for n, t in a.takes.items()],
            )
            for a in actions.offered(permissions, version)
        ],
    )
    if not screen:
        return request
    seen = turn.asked.screen or {}
    return AssistantTurnRequestV2.model_validate(
        {
            **request.model_dump(),
            "screen": seen.get("items", []),
            "recent_pages": seen.get("recent", []),
        }
    )


def pointed(
    reply: AssistantReply, asked: AssistantMessage
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """The element of the person's screen the reply points at, copied from the outline
    their message sent (so its name is the page's own words, never the model's), or why it
    was dropped: ``not_on_screen`` when the outline has no such reference."""
    if not isinstance(reply, AssistantReplyV2) or reply.highlight is None:
        return None, []
    ref = reply.highlight.ref
    items = (asked.screen or {}).get("items", [])
    found = next((dict(i) for i in items if i.get("ref") == ref), None)
    if found is None:
        return None, [{"kind": "highlight", "key": ref, "reason": "not_on_screen"}]
    return found, []


@dataclass(frozen=True)
class Flagged:
    """What the reply's checks flagged (``mos.agents.validation``): a record id the tools
    never showed, and proposals naming an id the tools never showed."""

    record_not_read: bool = False
    proposals_not_read: frozenset[int] = frozenset()


def flagged(issues: Sequence[Any]) -> Flagged:
    """From the execution's issues (codes and paths)."""
    record = any(i.code == "record_not_read" for i in issues)
    unread = frozenset(
        int(i.path.removeprefix("proposals[").removesuffix("]"))
        for i in issues
        if i.code == "id_not_read"
    )
    return Flagged(record, unread)


async def known_for(
    session: AsyncSession,
    brand_id: UUID,
    person: UUID,
    permissions: frozenset[str],
    *,
    now: datetime | None = None,
    source_ids: Sequence[UUID] = (),
) -> actions.Known:
    """The brand's time zone (and today there, from ``now``), its scheduled tasks that were
    not removed, each with whether ``person`` may manage it when someone else made it
    (``schedules.can_manage_task``'s rule), its active sites, and of ``source_ids`` those
    that are its Search Console report sources, with their names."""
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    tasks = await schedules.list_tasks(session, brand_id, limit=schedules.MAX_LIST)
    try:
        today = now.astimezone(ZoneInfo(brand.timezone)).date() if now is not None else None
    except (ZoneInfoNotFoundError, ValueError):
        today = now.date() if now is not None else None
    sources: dict[UUID, str] = {}
    for source_id in dict.fromkeys(source_ids):
        try:
            source = await research.get_source(session, brand_id, source_id)
        except ProblemError:
            continue
        if source.kind == SEARCH_REPORT:
            sources[source.id] = _name(source.title)
    return actions.Known(
        brand.timezone,
        {
            t.id: actions.TaskView(
                t.kind,
                t.title,
                t.status,
                schedules.schedule_text(t),
                theirs_to_manage=(others := schedules.kind_of(t.kind).others) is None
                or t.created_by == person
                or others in permissions,
            )
            for t in tasks
        },
        today=today,
        sites={
            s.id: _name(s.name)
            for s in await sites.listed(session, brand_id)
            if s.status == "active"
        },
        sources=sources,
        entries=await _entries(session, brand_id, today),
        goals={g.id: _name(g.name) for g in await objectives.active_objectives(session, brand_id)},
        levels={
            action_type: await governance.resolve_autonomy(
                session, brand_id, department, None, action_type
            )
            for department, action_type in {
                a.follows for a in actions.ACTIONS.values() if a.follows is not None
            }
        },
    )


# How far ahead the AI team may be asked to make a calendar entry (as calendar.read reads).
ENTRY_DAYS: Final = 60


async def _entries(session: AsyncSession, brand_id: UUID, today: date | None) -> dict[UUID, str]:
    """The calendar entries the AI team may still make (no brief started), named for the
    card: "“topic” (Friday 2 January, instagram)"."""
    start = today or datetime.now(UTC).date()
    found = await calendar.entries(
        session,
        brand_id,
        start=start,
        end=start + timedelta(days=ENTRY_DAYS),
        statuses=("idea", "planned"),
        limit=calendar.ENTRIES_MAX,
    )
    named: dict[UUID, str] = {}
    for e in found:
        local = calendar.local_of(e)
        named[e.id] = (
            f"\u201c{_name(e.topic)}\u201d ({local:%A} {local.day} {local:%B}, {e.channel})"
        )
    return named


# A research source that cites one Search Console query report (``research.models``).
SEARCH_REPORT: Final = "search_query_report"
# A site or report name in a card is this long at most.
MAX_NAME: Final = 120


def _name(text: str) -> str:
    words = " ".join(text.split())
    return words if len(words) <= MAX_NAME else words[: MAX_NAME - 1].rstrip() + "\u2026"


def _source_ids(reply: AssistantReply) -> list[UUID]:
    found: list[UUID] = []
    for proposal in reply.proposals:
        for arg in proposal.args:
            if arg.name == "source_id" and arg.value:
                try:
                    found.append(UUID(arg.value.strip()))
                except ValueError:
                    continue
    return found


def checked_reply(
    reply: AssistantReply,
    *,
    permissions: frozenset[str],
    read: frozenset[str],
    flags: Flagged,
    known: actions.Known | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """The destination, proposals, dropped items and source refs that pass the catalogues
    for this person (deterministic; nothing here asks a model). ``known``: the brand's time
    zone and scheduled tasks, for proposals about scheduled tasks."""
    dropped: list[dict[str, Any]] = []
    destination: dict[str, Any] | None = None
    if reply.destination is not None:
        found = destinations.check(
            reply.destination.key,
            reply.destination.record_id,
            permissions,
            record_read=not flags.record_not_read,
        )
        destination = found.destination
        dropped += found.dropped
    proposals: list[dict[str, Any]] = []
    for i, proposal in enumerate(reply.proposals):
        if i in flags.proposals_not_read:
            dropped.append(
                {"kind": "proposal", "key": proposal.action[:80], "reason": "id_not_read"}
            )
            continue
        pairs = [(a.name, a.value) for a in proposal.args]
        result = actions.check(proposal.action, pairs, permissions, known)
        if result.dropped is not None:
            dropped.append(result.dropped)
        elif result.link is not None:
            page, record, prefill = result.link
            if destination is not None and destination["key"] != page:
                dropped.append(
                    {"kind": "proposal", "key": proposal.action, "reason": "another_page_given"}
                )
                continue
            link = destinations.check(page, record, permissions, prefill=prefill)
            dropped += link.dropped
            destination = link.destination or destination
        elif result.proposal is not None:
            proposals.append({"index": len(proposals), **result.proposal})
    refs = [r for r in dict.fromkeys(reply.source_refs) if r in read]
    dropped += [
        {"kind": "source_ref", "key": r[:80], "reason": "not_read"}
        for r in dict.fromkeys(reply.source_refs)
        if r not in read
    ]
    return destination, proposals, dropped, refs


async def _checked(
    session: AsyncSession,
    turn: Turn,
    reply: AssistantReply,
    *,
    permissions: frozenset[str],
    read: frozenset[str],
    flags: Flagged,
    now: datetime,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """``checked_reply`` with what the checks read from the brand, when it has proposals."""
    known = (
        await known_for(
            session,
            turn.conversation.brand_id,
            turn.conversation.user_id,
            permissions,
            now=now,
            source_ids=_source_ids(reply),
        )
        if reply.proposals
        else None
    )
    return checked_reply(reply, permissions=permissions, read=read, flags=flags, known=known)


# Why ``checked_reply`` drops an item, beside ``actions.DROP_REASONS`` and
# ``destinations.DROP_REASONS`` (the web app has a sentence for each; a test checks it).
DROP_REASONS: Final = frozenset({"id_not_read", "another_page_given", "not_read", "not_on_screen"})


def _finished(reply: AssistantMessage, conversation: AssistantConversation, now: datetime) -> None:
    reply.finished_at = now
    conversation.last_message_at = now


async def answer(
    session: AsyncSession,
    ctx: OrgContext,
    turn: Turn,
    *,
    execution_id: UUID,
    reply: AssistantReply,
    permissions: frozenset[str],
    read: frozenset[str],
    flags: Flagged,
    now: datetime,
) -> AssistantMessage:
    """Records the agent's checked reply: the text, the page that passed and the proposals
    that passed (``proposed``, waiting for the person), with what was dropped and why."""
    destination, proposals, dropped, refs = await _checked(
        session, turn, reply, permissions=permissions, read=read, flags=flags, now=now
    )
    highlight, missed = pointed(reply, turn.asked)
    row = turn.reply
    row.status = "answered"
    row.text = reply.text
    row.highlight = highlight
    dropped += missed
    row.destination = destination
    row.proposals = proposals
    row.dropped = dropped
    row.source_refs = refs
    row.agent_execution_id = execution_id
    _finished(row, turn.conversation, now)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "assistant.reply_recorded",
        "assistant_message",
        row.id,
        {
            "conversation_id": str(turn.conversation.id),
            "agent_execution_id": str(execution_id),
            "destination": destination["key"] if destination else None,
            "proposals": [p["action"] for p in proposals],
            "dropped": [f"{d['kind']}:{d['reason']}" for d in dropped],
            "highlight": highlight["ref"] if highlight else None,
        },
    )
    return row


async def hold(
    session: AsyncSession,
    ctx: OrgContext,
    turn: Turn,
    *,
    execution_id: UUID,
    numbers: int,
    now: datetime,
    reply: AssistantReply | None = None,
    permissions: frozenset[str] = frozenset(),
    read: frozenset[str] = frozenset(),
    flags: Flagged | None = None,
) -> AssistantMessage:
    """The reply had ``numbers`` figures no tool showed: the person gets our sentence, never
    the model's text (it stays on the agent execution). The page and the requests in
    ``reply`` are checked as ``answer`` checks them and kept: they are written by code from
    the catalogues, not the model's words, so a held text does not take a request that
    passed every check away from the person."""
    destination: dict[str, Any] | None = None
    proposals: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    if reply is not None:
        destination, proposals, dropped, _refs = await _checked(
            session,
            turn,
            reply,
            permissions=permissions,
            read=read,
            flags=flags or Flagged(),
            now=now,
        )
    row = turn.reply
    row.status = "held"
    row.reason = HELD_NUMBER
    row.text = HELD_KEPT if destination is not None or proposals else PLAIN[HELD_NUMBER]
    row.destination = destination
    row.proposals = proposals
    row.dropped = dropped
    row.agent_execution_id = execution_id
    _finished(row, turn.conversation, now)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "assistant.reply_held",
        "assistant_message",
        row.id,
        {
            "conversation_id": str(turn.conversation.id),
            "agent_execution_id": str(execution_id),
            "reason": HELD_NUMBER,
            "numbers": numbers,
            "destination": destination["key"] if destination else None,
            "proposals": [p["action"] for p in proposals],
            "dropped": [f"{d['kind']}:{d['reason']}" for d in dropped],
        },
    )
    return row


async def fail(
    session: AsyncSession,
    ctx: OrgContext,
    turn: Turn,
    reason: str,
    *,
    execution_id: UUID | None = None,
    now: datetime,
) -> AssistantMessage:
    """The turn ended without an answer; the person sees why, in plain words."""
    return await _fail_row(
        session, ctx, turn.conversation, turn.reply, reason, execution_id=execution_id, now=now
    )


async def _fail_row(
    session: AsyncSession,
    ctx: OrgContext,
    conversation: AssistantConversation,
    row: AssistantMessage,
    reason: str,
    *,
    execution_id: UUID | None,
    now: datetime,
) -> AssistantMessage:
    row.status = "failed"
    row.reason = reason if reason in PLAIN else "turn_failed"
    row.text = PLAIN[row.reason]
    row.agent_execution_id = execution_id
    _finished(row, conversation, now)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "assistant.reply_failed",
        "assistant_message",
        row.id,
        {
            "conversation_id": str(conversation.id),
            "agent_execution_id": str(execution_id) if execution_id else None,
            "reason": row.reason,
        },
    )
    return row


# --- confirming a proposal (the person's side) ----------------------------------------------


def expires_at(reply: AssistantMessage) -> datetime | None:
    """When the reply's proposals can no longer be confirmed."""
    return reply.finished_at + PROPOSAL_TTL if reply.finished_at is not None else None


def _failed_sentence(problem: ProblemError) -> str:
    title = problem.title.rstrip(".")
    return f"This could not be done: {title[:1].upper()}{title[1:]}."[:300]


async def confirm(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    message_id: UUID,
    index: int,
    *,
    now: datetime,
    sign_in: executors.SignIn | None = None,
) -> AssistantMessage:
    """Runs proposal ``index`` of the caller's reply ``message_id`` as the caller and records
    the result on it: ``confirmed`` with what it made and where to see it, or ``failed`` with
    the module's reason in a sentence. 404 for anyone else's reply; 403 when the caller lacks
    the action's permission now (for a scheduled task, its kind's, with the brand); 409
    ``proposal_used`` once it ran or failed, 409 ``proposal_expired`` past ``PROPOSAL_TTL``.

    A settings change (``executors.SETTINGS``) asks ``sign_in`` for a recent second factor
    when it gives the AI more room, as its page does: the challenge (401) rolls the change
    back and leaves the proposal waiting, so the person confirms it's them and presses
    Confirm again."""
    who = _person(ctx)
    reply = await session.scalar(
        select(AssistantMessage)
        .where(
            AssistantMessage.id == message_id,
            AssistantMessage.user_id == who,
            AssistantMessage.role == "assistant",
        )
        .with_for_update()
    )
    conversation = (
        await session.get(AssistantConversation, reply.conversation_id) if reply else None
    )
    if reply is None or conversation is None or conversation.brand_id != brand_id:
        raise not_found("proposal")
    if not 0 <= index < len(reply.proposals):
        raise not_found("proposal")
    proposal: dict[str, Any] = reply.proposals[index]
    if proposal["status"] != "proposed":
        # Answered already (two windows, or twice): it may have run or been refused.
        then = "was already done" if proposal["status"] == "confirmed" else "was already tried"
        raise ProblemError(409, "proposal_used", f"this request {then}")
    ends = expires_at(reply)
    if ends is None or now >= ends:
        raise ProblemError(409, "proposal_expired", "this request expired; ask again")
    action = actions.ACTIONS.get(proposal["action"])
    run = executors.EXECUTORS.get(proposal["action"])
    setting = executors.SETTINGS.get(proposal["action"])
    if action is None or (run is None and setting is None) or action.step_up:
        raise ProblemError(409, "proposal_not_runnable", "this request cannot run from the chat")
    if setting is not None and sign_in is None:
        raise ProblemError(409, "proposal_not_runnable", "this change needs the sign-in check")
    try:
        args = actions.parsed(action, proposal["args"])
    except ValidationError:
        raise ProblemError(409, "proposal_not_runnable", "this request no longer fits") from None
    missing = await executors.missing_permission(session, ctx, brand_id, action, args)
    if missing is not None:
        raise forbidden(missing)
    data: dict[str, Any] = {
        "conversation_id": str(conversation.id),
        "index": index,
        "action": action.key,
    }
    try:
        async with session.begin_nested():
            if setting is not None:
                assert sign_in is not None  # noqa: S101 (checked above)
                done = await setting(session, ctx, brand_id, args, sign_in)
            else:
                assert run is not None  # noqa: S101 (checked above)
                done = await run(session, ctx, brand_id, args, now.date())
    except ProblemError as problem:
        if problem.code == step_up.CHALLENGE_ERROR:
            raise  # nothing changed; the proposal waits for Confirm after the sign-in code
        updated = {
            **proposal,
            "status": "failed",
            "result": None,
            "failure": problem.code,
            "result_text": _failed_sentence(problem),
            "decided_at": now.isoformat(),
        }
        event = "assistant.proposal_failed"
        data["code"] = problem.code
    else:
        updated = {
            **proposal,
            "status": "confirmed",
            "result": {
                "kind": done.kind,
                "id": str(done.id) if done.id else None,
                "path": done.path,
            },
            "result_text": done.sentence,
            "decided_at": now.isoformat(),
        }
        event = "assistant.proposal_confirmed"
        data |= {"result_kind": done.kind, "result_id": str(done.id) if done.id else None}
    reply.proposals = [*reply.proposals[:index], updated, *reply.proposals[index + 1 :]]
    await session.flush()
    await audit.record(session, ctx, event, "assistant_message", reply.id, data)
    return reply
