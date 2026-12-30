"""First Hello: comments on the brand's posts answered as soon as they are read.

A person turns it on for a brand (``set_enabled``); it is off until then, and it cannot be
turned on while the community manager (``d9.community_manager``) has no active version
delegated ``community.reply``. With it on:

1. Every sync that keeps new comments (``consider``, from ``mos.community.service.ingest``)
   starts the community manager on the brand's untouched comments, as if a person had
   pressed "Suggest replies" (a ``community_triage`` with ``auto``), at most one at a time
   and ``MAX_DAILY_RUNS`` a day. WhatsApp messages are the sales assistant's and are left out.
2. When it has answered (``after_triage``, from ``mos.community.triage.record_answer``), code
   decides for each comment, never the model alone (``decide``):

   - an escalated comment (``escalation_terms@1`` or the agent said so) waits for a person;
   - a customer who asks for a person, is abusive or wants to cancel or stop
     (``sales_handoff_words@1``) is escalated to a person;
   - a complaint is answered by a person, starting from the suggested reply;
   - spam and comments that need no reply are left alone;
   - a reply the agent was not fully sure of, one that states a number or a link, or one
     that promises something (``sales_commitment_words@1``: a discount, something free, a
     booking, a date) waits for a person;
   - only praise and simple questions with a checked reply go on: at the brand's level 1
     (advice only) the reply stays on the comment as a suggestion; from level 2 it becomes a
     ``community.reply`` asked of the Action Gateway in the agent's name
     (``mos.community.replies.request_as_agent``), so the brand's level, pauses, policy rules
     and approvals decide whether it goes out. At L4 a routine reply goes alone, within 50 a
     day per channel for the brand's agents (AUTONOMY_POLICY.md §5).

3. Right before each attempt, and while it waits for an approval (``recheck``), code checks
   again: a person answered first or set the comment aside, First Hello was turned off, or
   the level is now 1. Turning it off fails its replies that have not gone.

Nothing is sent from here, and the agent never sees anything but the comments and the
brand's guidelines.
"""

import re
import statistics
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.definition import AgentDefinition
from mos.agents.registry import registry as agent_registry
from mos.audit import service as audit
from mos.community import messages, replies, sales_assistant, triage, whatsapp
from mos.community.escalation import answer_commits, customer_needs_person
from mos.community.first_hello_models import (
    KINDS,
    MAX_ASSISTANT_NAME,
    PLATFORMS,
    FirstHelloAnswer,
    FirstHelloProfile,
    FirstHelloSetting,
)
from mos.community.models import (
    MAX_TRIAGE_COMMENTS,
    OPEN_TRIAGE,
    CommunityComment,
    CommunityReply,
    CommunityTriage,
)
from mos.core.db import OrgContext
from mos.core.disclosure import links
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.governance import service as governance
from mos.integrations.models import IntegrationAccount
from mos.outbox import service as outbox
from mos.publishing.models import Publication
from mos.tenancy.models import Brand

AGENT: Final = triage.AGENT
ACTION: Final = replies.ACTION
DEPARTMENT: Final = replies.DEPARTMENT
KIND: Final = "comments"
MESSAGES: Final = "messages"
# The switches of each platform (comments, private messages), and the channels they cover.
PLATFORM_OF: Final = {
    "instagram": "instagram",
    messages.INSTAGRAM_DM: "instagram",
    "facebook": "facebook",
    messages.MESSENGER: "facebook",
}
MESSAGE_CHANNEL: Final = {"instagram": messages.INSTAGRAM_DM, "facebook": messages.MESSENGER}
# Said when no name was given (owner 2026-12-29: "The brand can have a name for the
# assistant").
NO_NAME: Final = "the automated assistant"
# The brand's autonomy level from which First Hello's replies are asked of the gateway;
# below it (L1, advisory) they stay on the comment as suggestions.
ASK_FROM_LEVEL: Final = 2
ALONE_FROM_LEVEL: Final = 4
# Sorting runs a brand may have started for it in 24 hours (each one costs a model run);
# past it new comments wait for a person to press "Suggest replies", as before.
MAX_DAILY_RUNS: Final = 96
# Categories whose checked reply may go out without a person (AUTONOMY_POLICY.md §3,
# community.reply: FAQ, thanks).
SENDS: Final = frozenset({"question", "praise"})
# A figure (a price, a date, a count) or a currency sign: nobody checked it against anything.
_FIGURE: Final = re.compile(r"[\d₹$€£%]")

PERSON_FIRST: Final = "A person answered first or set the comment aside."
TAKEN_OVER: Final = "A person took this chat over: First Hello stays out of it until handed back."
HOLD_LOWERED: Final = "The AI level no longer lets First Hello send alone: no holding message."
HOLD_LATE: Final = "Too late for a holding message (more than 30 seconds): a person answers."
TURNED_OFF: Final = "First Hello was turned off before it was sent."
LOWERED: Final = (
    "The AI level for these replies is now 1 (suggest only): the reply waits on the comment."
)


def active_agent(action: str = ACTION) -> AgentDefinition | None:
    """The community manager's active version, if it is delegated ``action``
    (``community.reply``, or ``community.review_reply`` for reviews)."""
    agents = agent_registry()
    definition = agents.get(AGENT)
    if definition is None or action not in agents.delegated(definition.ref):
        return None
    return definition


def is_ours(agent_ref: str | None) -> bool:
    """Whether a reply was asked for by First Hello (``d9.community_manager@<n>``)."""
    return agent_ref is not None and agent_ref.split("@", 1)[0] == AGENT


# --- the setting -----------------------------------------------------------------------------


@dataclass(frozen=True)
class ChannelLevel:
    channel: str
    level: int

    @property
    def sends_alone(self) -> bool:
        return self.level >= ALONE_FROM_LEVEL


@dataclass(frozen=True)
class State:
    kind: str
    enabled: bool
    # The community manager has an active version delegated replies (it passed its eval).
    ready: bool
    # The brand's autonomy level for comment replies on each channel it has connected.
    channels: tuple[ChannelLevel, ...]
    changed_by: UUID | None
    changed_at: datetime | None
    # Comments: the four switches (Instagram, Facebook; comments, private messages).
    switches: tuple["SwitchState", ...] = ()
    assistant_name: str | None = None


@dataclass(frozen=True)
class SwitchState:
    platform: str
    kind: str
    enabled: bool
    # The platform has its own switch; without one its comments follow the switch for all
    # comments (private messages are off until turned on).
    own: bool
    # The community manager may be turned on for this kind (passed its evaluation).
    ready: bool
    changed_by: UUID | None
    changed_at: datetime | None


async def setting_of(
    session: AsyncSession,
    brand_id: UUID,
    kind: str = KIND,
    *,
    platform: str | None = None,
    lock: bool = False,
) -> FirstHelloSetting | None:
    """The brand's switch for ``kind``: for all comments (no ``platform``), or one
    platform's."""
    query = select(FirstHelloSetting).where(
        FirstHelloSetting.brand_id == brand_id,
        FirstHelloSetting.kind == kind,
        FirstHelloSetting.channel.is_(None)
        if platform is None
        else FirstHelloSetting.channel == platform,
    )
    return await session.scalar(query.with_for_update() if lock else query)


async def is_on(session: AsyncSession, brand_id: UUID, kind: str = KIND) -> bool:
    """Whether the brand has First Hello on for ``kind`` (for comments: any comment or
    private message switch; they are then read every couple of minutes,
    ``mos.orchestration`` AccountSync)."""
    kinds = (KIND, MESSAGES) if kind == KIND else (kind,)
    on = await session.scalar(
        select(FirstHelloSetting.id)
        .where(
            FirstHelloSetting.brand_id == brand_id,
            FirstHelloSetting.kind.in_(kinds),
            FirstHelloSetting.enabled.is_(True),
        )
        .limit(1)
    )
    return on is not None


@dataclass(frozen=True)
class Switches:
    """The brand's First Hello switches for comments and private messages, decided in code:
    a platform's own comment switch wins over the switch for all comments; private messages
    have only their platform's, off until a person turns it on."""

    all_comments: FirstHelloSetting | None
    own: Mapping[tuple[str, str], FirstHelloSetting]

    @property
    def comments_on_all(self) -> bool:
        return self.all_comments is not None and self.all_comments.enabled

    def comments_on(self, platform: str) -> bool:
        row = self.own.get((KIND, platform))
        if row is not None:
            return row.enabled
        return self.all_comments is not None and self.all_comments.enabled

    def on(self, channel: str) -> bool:
        """Whether First Hello answers on this comment or message channel now."""
        platform = PLATFORM_OF.get(channel)
        if channel in messages.CHANNELS:
            row = self.own.get((MESSAGES, platform or ""))
            return row is not None and row.enabled
        if platform is None:
            return self.all_comments is not None and self.all_comments.enabled
        return self.comments_on(platform)

    def starter(self, kind: str) -> UUID | None:
        """The person who last turned on a switch of ``kind``: what it asks for keeps them
        as the person who started it."""
        rows = [r for (k, _), r in self.own.items() if k == kind and r.enabled]
        if kind == KIND and self.all_comments is not None and self.all_comments.enabled:
            rows.append(self.all_comments)
        if not rows:
            return None
        return max(rows, key=lambda r: r.changed_at).changed_by


async def switches(session: AsyncSession, brand_id: UUID) -> Switches:
    rows = list(
        await session.scalars(
            select(FirstHelloSetting).where(
                FirstHelloSetting.brand_id == brand_id,
                FirstHelloSetting.kind.in_((KIND, MESSAGES)),
            )
        )
    )
    return Switches(
        all_comments=next((r for r in rows if r.kind == KIND and r.channel is None), None),
        own={(r.kind, r.channel): r for r in rows if r.channel is not None},
    )


async def level(
    session: AsyncSession, brand_id: UUID, channel: str, action: str | None = None
) -> int:
    """The brand's level for First Hello's reply on ``channel``: a private message's reply is
    ``community.message_reply`` on its account's channel (``replies.gateway_channel``)."""
    return await governance.resolve_autonomy(
        session,
        brand_id,
        DEPARTMENT,
        replies.gateway_channel(channel),
        action or replies.action_for(channel),
    )


async def _channels(session: AsyncSession, brand_id: UUID) -> list[str]:
    """The brand's connected accounts' channels that take comment replies."""
    found = await session.scalars(
        select(IntegrationAccount.channel)
        .where(
            IntegrationAccount.brand_id == brand_id,
            IntegrationAccount.status == "connected",
            IntegrationAccount.channel.in_(
                [c for c in replies.REPLY_LIMITS if c != whatsapp.CHANNEL]
            ),
        )
        .distinct()
    )
    return sorted(found)


async def state(session: AsyncSession, brand_id: UUID, kind: str = KIND) -> State:
    row = await setting_of(session, brand_id, kind)
    channels = tuple(
        [
            ChannelLevel(c, await level(session, brand_id, c))
            for c in await _channels(session, brand_id)
        ]
    )
    listed: tuple[SwitchState, ...] = ()
    name = None
    if kind == KIND:
        now = await switches(session, brand_id)
        ready = {
            KIND: active_agent() is not None,
            MESSAGES: active_agent(messages.REPLY) is not None,
        }
        found = []
        for platform in PLATFORMS:
            for each in (KIND, MESSAGES):
                own = now.own.get((each, platform))
                on = now.comments_on(platform) if each == KIND else own is not None and own.enabled
                found.append(
                    SwitchState(
                        platform=platform,
                        kind=each,
                        enabled=on,
                        own=own is not None,
                        ready=ready[each],
                        changed_by=own.changed_by if own else None,
                        changed_at=own.changed_at if own else None,
                    )
                )
        listed = tuple(found)
        name = await assistant_name(session, brand_id)
    return State(
        kind=kind,
        enabled=row is not None and row.enabled,
        ready=active_agent() is not None,
        channels=channels,
        changed_by=row.changed_by if row else None,
        changed_at=row.changed_at if row else None,
        switches=listed,
        assistant_name=name,
    )


async def save_setting(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    kind: str,
    enabled: bool,
    *,
    action: str = ACTION,
    platform: str | None = None,
) -> bool:
    """A person turns First Hello on or off for one kind of message (on one platform, if
    given); whether it was on before. ``action`` is the reply the community manager must be
    delegated to turn it on."""
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person turns First Hello on or off")
    if kind not in KINDS:
        raise ProblemError(422, "validation_failed", f"First Hello answers {', '.join(KINDS)}")
    if enabled and active_agent(action) is None:
        raise ProblemError(
            409,
            "assistant_not_ready",
            "the community manager has not passed its evaluation for sending replies yet",
        )
    if platform is not None and (platform not in PLATFORMS or kind == "reviews"):
        raise ProblemError(422, "validation_failed", f"a switch is for {' or '.join(PLATFORMS)}")
    if kind == MESSAGES and platform is None:
        raise ProblemError(422, "validation_failed", "private messages are switched per platform")
    row = await setting_of(session, brand_id, kind, platform=platform, lock=True)
    before = row.enabled if row is not None else False
    # A platform's first own switch is kept and audited even when it says what the switch
    # for all comments did.
    changed = before != enabled or row is None
    now = datetime.now(UTC)
    if row is None:
        row = FirstHelloSetting(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            kind=kind,
            channel=platform,
            enabled=enabled,
            changed_by=ctx.user_id,
            changed_at=now,
        )
        session.add(row)
    elif before != enabled:
        row.enabled = enabled
        row.changed_by = ctx.user_id
        row.changed_at = now
    await session.flush()
    if changed:
        await audit.record(
            session,
            ctx,
            "first_hello.turned_on" if enabled else "first_hello.turned_off",
            "first_hello_setting",
            row.id,
            {
                "brand_id": str(brand_id),
                "kind": kind,
                "platform": platform,
                "before": {"enabled": before},
                "enabled": enabled,
            },
        )
    return before


async def set_enabled(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, kind: str, enabled: bool
) -> State:
    """A person turns First Hello on or off for comments (reviews:
    ``mos.reputation.first_hello.set_enabled``)."""
    if kind != KIND:
        raise ProblemError(422, "validation_failed", f"First Hello here answers {KIND}")
    before = await save_setting(session, ctx, brand_id, kind, enabled)
    if before and not enabled:
        await stop_where_off(session, ctx, brand_id)
    if enabled and not before:
        await consider(session, ctx, brand_id)
    return await state(session, brand_id, kind)


async def set_switch(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    platform: str,
    kind: str,
    enabled: bool,
) -> State:
    """A person turns one platform's comments or private messages on or off. A platform's
    comment switch wins over the switch for all comments; private messages are off until a
    person turns them on, and need the community manager delegated
    ``community.message_reply``. Turning one off stops its replies that have not gone."""
    if kind not in (KIND, MESSAGES):
        raise ProblemError(
            422, "validation_failed", "a platform switch is for comments or messages"
        )
    action = messages.REPLY if kind == MESSAGES else ACTION
    channel = MESSAGE_CHANNEL.get(platform, platform) if kind == MESSAGES else platform
    # What the platform did before: its comments may have followed the switch for all.
    before = (await switches(session, brand_id)).on(channel)
    await save_setting(session, ctx, brand_id, kind, enabled, action=action, platform=platform)
    if before and not enabled:
        await stop_where_off(session, ctx, brand_id)
    if enabled and not before:
        await consider(session, ctx, brand_id)
    return await state(session, brand_id, KIND)


async def stop_where_off(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> int:
    """Fails First Hello's replies that have not gone on each channel whose switch is off
    now."""
    now = await switches(session, brand_id)
    return await stop_waiting_replies(
        session, ctx, brand_id, TURNED_OFF, keep=lambda channel: now.on(channel)
    )


# --- the assistant's name --------------------------------------------------------------------


async def assistant_name(session: AsyncSession, brand_id: UUID) -> str | None:
    return await session.scalar(
        select(FirstHelloProfile.assistant_name).where(FirstHelloProfile.brand_id == brand_id)
    )


async def name_assistant(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, name: str | None
) -> str | None:
    """A person names the brand's assistant (said when it tells a customer they are talking
    to an automated assistant); an empty name goes back to "the automated assistant"."""
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person names the assistant")
    cleaned = " ".join((name or "").split())
    if len(cleaned) > MAX_ASSISTANT_NAME:
        raise ProblemError(
            422, "validation_failed", f"a name has at most {MAX_ASSISTANT_NAME} characters"
        )
    if links(cleaned) or _FIGURE.search(cleaned):
        raise ProblemError(422, "validation_failed", "a name has no numbers or links")
    row = await session.scalar(
        select(FirstHelloProfile).where(FirstHelloProfile.brand_id == brand_id).with_for_update()
    )
    before = row.assistant_name if row is not None else None
    if row is None:
        row = FirstHelloProfile(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            assistant_name=cleaned or None,
            changed_by=ctx.user_id,
            changed_at=datetime.now(UTC),
        )
        session.add(row)
    else:
        row.assistant_name = cleaned or None
        row.changed_by = ctx.user_id
        row.changed_at = datetime.now(UTC)
    await session.flush()
    after = cleaned or None
    if before != after:
        await audit.record(
            session,
            ctx,
            "first_hello.assistant_named",
            "brand",
            brand_id,
            {"before": {"assistant_name": before}, "assistant_name": after},
        )
    return after


# --- starting the community manager ----------------------------------------------------------


def _untouched_comments() -> object:
    return (
        (CommunityComment.status == "new")
        & CommunityComment.category.is_(None)
        & (CommunityComment.channel != whatsapp.CHANNEL)
        # Private messages get their own switches (First Hello part 4).
        & CommunityComment.channel.notin_(messages.CHANNELS)
    )


async def consider(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID
) -> CommunityTriage | None:
    """Starts the community manager on the brand's untouched comments when First Hello is on,
    none is already reading and today's runs are not used up. Decided by code; nothing is
    sent."""
    now = await switches(session, brand_id)
    starter = now.starter(KIND) or now.starter(MESSAGES)
    if starter is None or active_agent() is None:
        return None
    chats = [
        c
        for p in PLATFORMS
        if now.on(c := MESSAGE_CHANNEL[p]) and active_agent(messages.REPLY) is not None
    ]
    # The channels First Hello answers comments on now: a platform's own switch wins.
    off = [c for c in PLATFORM_OF if c not in messages.CHANNELS and not now.on(c)]
    only = None if now.comments_on_all else [c for c in PLATFORM_OF if now.on(c)]
    open_now = await session.scalar(
        select(func.count())
        .select_from(CommunityTriage)
        .where(
            CommunityTriage.brand_id == brand_id,
            CommunityTriage.kind == KIND,
            CommunityTriage.status.in_(OPEN_TRIAGE),
        )
    )
    if open_now:
        # The open one ends with ``after_triage``, which looks again.
        return None
    since = datetime.now(UTC) - timedelta(hours=24)
    runs = await session.scalar(
        select(func.count())
        .select_from(CommunityTriage)
        .where(
            CommunityTriage.brand_id == brand_id,
            CommunityTriage.auto.is_(True),
            CommunityTriage.kind == KIND,
            CommunityTriage.created_at >= since,
        )
    )
    if (runs or 0) >= MAX_DAILY_RUNS:
        return None
    comments = (
        list(
            await session.scalars(
                select(CommunityComment)
                .join(
                    IntegrationAccount,
                    IntegrationAccount.id == CommunityComment.integration_account_id,
                )
                .where(
                    CommunityComment.brand_id == brand_id,
                    _untouched_comments(),  # type: ignore[arg-type]
                    CommunityComment.channel.notin_(off)
                    if only is None
                    else CommunityComment.channel.in_(only),
                    # History read on first connect (a month of comments) is shown, never
                    # answered on its own: only what was written once the account was
                    # connected.
                    CommunityComment.commented_at >= IntegrationAccount.connected_at,
                )
                .order_by(CommunityComment.commented_at.desc(), CommunityComment.id.desc())
                .limit(MAX_TRIAGE_COMMENTS)
            )
        )
        if now.starter(KIND) is not None
        else []
    )
    if chats:
        waiting = await messages.waiting(session, brand_id, chats)
        # Questions about the brand's products go to the sales assistant, which answers from
        # the catalog with WhatsApp's checks (part 4, PR 6); the manager answers the rest.
        starter_dm = now.starter(MESSAGES)
        if starter_dm is not None:
            taken = await sales_assistant.consider_messages(
                session, ctx, brand_id, waiting, starter_dm
            )
            waiting = [c for c in waiting if c.id not in taken]
        comments = (waiting + comments)[:MAX_TRIAGE_COMMENTS]
    if not comments:
        return None
    return await triage.record_request(session, ctx, brand_id, comments, starter, auto=True)


# --- what becomes of each suggestion ---------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    """``status`` is what First Hello does (``ask``: the reply goes to the gateway, decided
    by the level), with ``code`` and ``reason`` in plain words when a person answers or
    nothing is done. ``rule`` is the word rule that matched, for the audit log."""

    status: str
    code: str | None = None
    reason: str | None = None
    rule: str | None = None


def decide(
    *,
    category: str,
    confidence: str,
    comment: str,
    reply: str | None,
    allowed_links: Collection[str] = (),
) -> Decision:
    """Whether the community manager's suggestion may be asked of the gateway, or a person
    answers. Deterministic: the model's own category and confidence can only send it to a
    person. ``allowed_links`` are the links a reply may hold as they are (the person's own
    booking page from Lead Hunter); any other link, and any number outside them, still goes
    to a person."""
    if category == "escalate":
        return Decision(
            "handed_off", "escalated", "It names something a person must answer: it waits for you."
        )
    asked = customer_needs_person(comment)
    if asked is not None:
        return Decision(
            "handed_off",
            "escalated",
            "The customer asks for a person, is upset, or wants to cancel or stop.",
            asked.because(),
        )
    if category == "complaint":
        return Decision(
            "handed_off",
            "complaint",
            "An unhappy customer: a person answers. The suggested reply is there to start from.",
        )
    if category not in SENDS or reply is None or not reply.strip():
        return Decision("skipped", reason="Nothing to answer: spam, or no reply needed.")
    if confidence != "high":
        return Decision(
            "handed_off", "not_confident", "The AI was not fully sure: check the reply and send it."
        )
    checked = _without(reply, allowed_links)
    if links(checked) or _FIGURE.search(checked):
        return Decision(
            "handed_off",
            "needs_check",
            "The reply states a number or a link nobody checked: check it and send it.",
        )
    promise = answer_commits(reply)
    if promise is not None:
        return Decision(
            "handed_off",
            "always_human",
            f"The reply promises {promise.topic}: a person decides.",
            promise.because(),
        )
    return Decision("ask")


async def _to_person(
    session: AsyncSession, ctx: OrgContext, comment: CommunityComment, because: str
) -> None:
    """The comment goes to a person by rule; nothing is sent."""
    if comment.status != "new":
        return
    comment.status = "escalated"
    comment.escalated_because = because[:300]
    await session.flush()
    data = {"before": {"status": "new"}, "status": "escalated", "because": because[:300]}
    await audit.record(
        session, ctx, "community.comment.decided", "community_comment", comment.id, data
    )
    await outbox.emit(
        session,
        ctx,
        "community.comment.decided",
        "community_comment",
        comment.id,
        data,
        brand_id=comment.brand_id,
    )


def _without(reply: str, allowed: Collection[str]) -> str:
    """``reply`` with each allowed link taken out where it stands whole (not as the start of a
    longer address), so only what is left is checked for links and numbers."""
    for link in allowed:
        reply = re.sub(re.escape(link) + r"(?=[.,;:!?)\"']*(?:\s|$))", " ", reply)
    return reply


async def after_triage(
    session: AsyncSession,
    ctx: OrgContext,
    row: CommunityTriage,
    agent_ref: str,
    applied: Sequence[tuple[CommunityComment, str, str]],
    booking_links: Mapping[UUID, str] | None = None,
    holdings: Mapping[UUID, str] | None = None,
) -> list[FirstHelloAnswer]:
    """What First Hello does with each comment the community manager just sorted for it
    (``applied``: the comment, its category and the agent's confidence). Only for a sorting
    First Hello started; then it looks for comments that came in meanwhile.
    ``booking_links`` holds, by comment, the booking page its author may be offered as it
    is (read again from Lead Hunter when the answer is kept). ``holdings`` holds, by private
    message, the holding message the agent wrote for a customer a person must answer."""
    if not row.auto:
        return []
    holdings = holdings or {}
    now = await switches(session, row.brand_id)
    made: list[FirstHelloAnswer] = []
    levels: dict[str, int] = {}
    for comment, category, confidence in applied:
        if comment.channel == whatsapp.CHANNEL:
            continue
        reply = comment.suggested_reply
        # A private message: the customer's earlier messages waiting in the chat are read
        # with it, so a refund asked two messages ago still goes to a person.
        before = await messages.earlier(session, comment)
        said = "\n".join([*(c.text for c in before), comment.text])
        decision = (
            decide(
                category=category,
                confidence=confidence,
                comment=said,
                reply=reply,
                allowed_links=[link] if (link := (booking_links or {}).get(comment.id)) else (),
            )
            if now.on(comment.channel)
            else Decision("skipped", reason=TURNED_OFF)
        )
        answer = FirstHelloAnswer(
            id=uuid7(),
            organization_id=row.organization_id,
            brand_id=row.brand_id,
            comment_id=comment.id,
            triage_id=row.id,
            channel=comment.channel,
            status=decision.status,
            category=category,
            confidence=confidence,
            answer=reply,
            handoff_code=decision.code,
            reason=decision.reason,
            agent_ref=agent_ref,
            data_realm=comment.data_realm,
        )
        if decision.code == "escalated" and decision.rule is not None:
            await _to_person(session, ctx, comment, decision.rule)
        if decision.status == "ask":
            assert reply is not None  # noqa: S101 (decide)
            if comment.channel not in levels:
                levels[comment.channel] = await level(session, row.brand_id, comment.channel)
            if levels[comment.channel] < ASK_FROM_LEVEL:
                answer.status = "suggested"
                answer.reason = (
                    "Your AI level for these replies is 1 (suggest only): the reply waits on "
                    "the comment for you to send."
                )
            else:
                if comment.channel in messages.CHANNELS and await messages.needs_disclosure(
                    session, comment
                ):
                    # Said in code, never left to the model: the customer learns they are
                    # talking to an automated assistant, by the name the brand gave it.
                    reply = f"{await _disclosure(session, row.brand_id)} {reply}"
                    answer.answer = reply
                try:
                    async with session.begin_nested():
                        asked = await replies.request_as_agent(
                            session,
                            ctx,
                            comment,
                            text=reply,
                            agent_ref=agent_ref,
                            starter=row.requested_by,
                            idempotency_key=f"first-hello:{comment.id}",
                        )
                    answer.status = "replied"
                    answer.reply_id = asked.reply.id
                except ProblemError as problem:
                    answer.status = "handed_off"
                    answer.handoff_code = "not_sent"
                    answer.reason = f"Not sent: {problem.title}."[:1000]
        elif decision.status == "handed_off" and now.on(comment.channel):
            held = await _hold(session, ctx, row, comment, holdings.get(comment.id), agent_ref)
            if held is not None:
                answer.reply_id = held
                answer.reason = f"{answer.reason} {HELD}"[:1000]
        session.add(answer)
        await session.flush()
        await audit.record(
            session,
            ctx,
            "first_hello.decided",
            "first_hello_answer",
            answer.id,
            {
                "brand_id": str(row.brand_id),
                "comment_id": str(comment.id),
                "triage_id": str(row.id),
                "status": answer.status,
                "handoff_code": answer.handoff_code,
                "rule": decision.rule,
                "reply_id": str(answer.reply_id) if answer.reply_id else None,
            },
        )
        made.append(answer)
    return made


HELD: Final = "A holding message told them a person will reply."


def holding_problem(text: str | None) -> str | None:
    """Why the agent's holding message may not go as it is, in code: it may only tell the
    customer a person will reply, so nothing with a figure, a link or a promise (a refund,
    a discount, a date), and nothing long."""
    if text is None or not text.strip():
        return "none written"
    if len(text) > messages.MAX_HOLDING:
        return "too long"
    if links(text) or _FIGURE.search(text):
        return "a number or a link"
    if answer_commits(text) is not None:
        return "a promise"
    return None


async def _hold(
    session: AsyncSession,
    ctx: OrgContext,
    row: CommunityTriage,
    comment: CommunityComment,
    text: str | None,
    agent_ref: str,
) -> UUID | None:
    """First Hello's holding message for a private message a person must answer: the
    agent's own words for this customer, checked in code, sent only when the brand's level
    lets First Hello's replies go alone, the chat is not taken over, no holding message
    went in this wait, and it is still within 20 seconds of the message reaching us. Never
    a stock sentence: when any of this fails nothing is sent, and the person answers."""
    if comment.channel not in messages.CHANNELS or holding_problem(text) is not None:
        return None
    assert text is not None  # noqa: S101 (holding_problem)
    if datetime.now(UTC) - comment.created_at > messages.HOLD_WITHIN:
        return None
    if await messages.taken_over(session, comment) is not None:
        return None
    if await messages.held_this_wait(session, comment):
        return None
    if await level(session, row.brand_id, comment.channel) < ALONE_FROM_LEVEL:
        return None
    said = text.strip()
    if await messages.needs_disclosure(session, comment):
        said = f"{await _disclosure(session, row.brand_id)} {said}"
    try:
        async with session.begin_nested():
            asked = await replies.request_as_agent(
                session,
                ctx,
                comment,
                text=said,
                agent_ref=agent_ref,
                starter=row.requested_by,
                idempotency_key=f"first-hello-hold:{comment.id}",
                holding=True,
            )
    except ProblemError:
        return None
    return asked.reply.id


async def disclosure_for(session: AsyncSession, brand_id: UUID) -> str:
    """The notice a private message from automation starts with, with the assistant's name
    (the sales assistant uses it too)."""
    return await _disclosure(session, brand_id)


async def _disclosure(session: AsyncSession, brand_id: UUID) -> str:
    brand = await session.get(Brand, brand_id)
    assert brand is not None  # noqa: S101 (FK)
    return messages.disclosure(brand.name, await assistant_name(session, brand_id))


# --- before each attempt ---------------------------------------------------------------------


async def skip(session: AsyncSession, ctx: OrgContext, answer: FirstHelloAnswer, why: str) -> None:
    answer.status = "skipped"
    answer.reason = why
    await session.flush()
    await audit.record(
        session,
        ctx,
        "first_hello.skipped",
        "first_hello_answer",
        answer.id,
        {"brand_id": str(answer.brand_id), "reason": why},
    )


async def recheck(session: AsyncSession, ctx: OrgContext, reply: CommunityReply) -> str | None:
    """Right before First Hello's reply is asked of the gateway or sent (and while it waits
    for an approval): why it must not go now, if so. None when it may go."""
    answer = await session.scalar(
        select(FirstHelloAnswer).where(FirstHelloAnswer.reply_id == reply.id).with_for_update()
    )
    if answer is None:
        return None
    comment = await session.get(CommunityComment, reply.comment_id)
    assert comment is not None  # noqa: S101 (composite FK)
    other = await session.scalar(
        select(CommunityReply.id)
        .where(
            CommunityReply.comment_id == comment.id,
            CommunityReply.id != reply.id,
            CommunityReply.status != "failed",
        )
        .limit(1)
    )
    why: str | None = None
    if reply.holding:
        # A holding message never answers the message, so an escalated one may still get it,
        # and the answer stays the person's whatever becomes of it.
        if other is not None or comment.status not in ("new", "escalated"):
            return PERSON_FIRST
        if await messages.taken_over(session, comment) is not None:
            return TAKEN_OVER
        if not (await switches(session, answer.brand_id)).on(reply.channel):
            return TURNED_OFF
        if await level(session, answer.brand_id, reply.channel) < ALONE_FROM_LEVEL:
            return HOLD_LOWERED
        if datetime.now(UTC) - comment.created_at > messages.HOLD_BY:
            return HOLD_LATE
        return None
    if comment.status != "new" or other is not None:
        why = PERSON_FIRST
    elif await messages.taken_over(session, comment) is not None:
        why = TAKEN_OVER
    else:
        if not (await switches(session, answer.brand_id)).on(reply.channel):
            why = TURNED_OFF
        elif await level(session, answer.brand_id, reply.channel) < ASK_FROM_LEVEL:
            why = LOWERED
    if why is not None and answer.status == "replied":
        await skip(session, ctx, answer, why)
    return why


async def reply_stopped(
    session: AsyncSession, ctx: OrgContext, reply_id: UUID, reason: str
) -> None:
    """First Hello's reply was stopped before it went (a person answered the comment)."""
    answer = await session.scalar(
        select(FirstHelloAnswer).where(FirstHelloAnswer.reply_id == reply_id).with_for_update()
    )
    if answer is not None and answer.status == "replied":
        await skip(session, ctx, answer, reason)


async def stop_waiting_replies(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    reason: str,
    *,
    keep: Callable[[str], bool] | None = None,
    chat: CommunityComment | None = None,
) -> int:
    """Fails First Hello's replies that have not gone yet (queued or waiting for an
    approval) for the brand: it was turned off (``keep``: on the channels it was not), or a
    person took ``chat`` over (only that chat's)."""
    query = select(CommunityReply).where(
        CommunityReply.brand_id == brand_id,
        CommunityReply.requested_by_agent.is_not(None),
        CommunityReply.status.in_(("queued", "awaiting_approval")),
    )
    if chat is not None:
        query = query.join(
            CommunityComment, CommunityComment.id == CommunityReply.comment_id
        ).where(
            CommunityComment.integration_account_id == chat.integration_account_id,
            CommunityComment.channel == chat.channel,
            CommunityComment.post_ref == chat.post_ref,
        )
    rows = [
        r
        for r in await session.scalars(
            query.with_for_update().execution_options(populate_existing=True)
        )
        if is_ours(r.requested_by_agent) and (keep is None or not keep(r.channel))
    ]
    for reply in rows:
        await replies.cancel(session, ctx, reply, reason)
        answer = await session.scalar(
            select(FirstHelloAnswer).where(FirstHelloAnswer.reply_id == reply.id).with_for_update()
        )
        if answer is not None and answer.status == "replied":
            await skip(session, ctx, answer, reason)
    return len(rows)


# --- reading ---------------------------------------------------------------------------------


def _of(kind: str) -> object:
    """The answers about one kind of message."""
    if kind == KIND:
        return FirstHelloAnswer.comment_id.is_not(None)
    return FirstHelloAnswer.review_id.is_not(None)


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    comment_id: UUID | None = None,
    kind: str = KIND,
    limit: int = 200,
) -> list[FirstHelloAnswer]:
    """What First Hello did with one kind of message, newest first."""
    query = select(FirstHelloAnswer).where(
        FirstHelloAnswer.brand_id == brand_id,
        _of(kind),  # type: ignore[arg-type]
    )
    if comment_id is not None:
        query = query.where(FirstHelloAnswer.comment_id == comment_id)
    return list(
        await session.scalars(
            query.order_by(FirstHelloAnswer.created_at.desc(), FirstHelloAnswer.id.desc()).limit(
                min(max(limit, 1), 200)
            )
        )
    )


@dataclass(frozen=True)
class Detail:
    """What a person reads beside one answer: the comment's words, the copy of our post it
    is on (None when we did not publish it), and how long the reply took to go: from the
    comment's own time to the platform confirming the reply, in whole seconds (None until
    then). The time includes the wait for the account's next read of its comments."""

    text: str
    post_text: str | None
    replied_in_seconds: int | None


def seconds(start: datetime, end: datetime) -> int:
    return max(int((end - start).total_seconds()), 0)


async def details(session: AsyncSession, answers: Sequence[FirstHelloAnswer]) -> dict[UUID, Detail]:
    """The ``Detail`` of each answer, by its id, read in three queries."""
    comments = {
        c.id: c
        for c in await session.scalars(
            select(CommunityComment).where(
                CommunityComment.id.in_({a.comment_id for a in answers if a.comment_id})
            )
        )
    }
    reply_ids = {a.reply_id for a in answers if a.reply_id is not None}
    sent = {
        r.id: r.verified_at
        for r in await session.scalars(
            select(CommunityReply).where(
                CommunityReply.id.in_(reply_ids), CommunityReply.status == "sent"
            )
        )
    }
    publication_ids = {c.publication_id for c in comments.values() if c.publication_id}
    publications = (
        {
            p.id: p
            for p in await session.scalars(
                select(Publication).where(Publication.id.in_(publication_ids))
            )
        }
        if publication_ids
        else {}
    )
    out: dict[UUID, Detail] = {}
    for answer in answers:
        comment = comments.get(answer.comment_id) if answer.comment_id else None
        if comment is None:
            continue
        verified = sent.get(answer.reply_id) if answer.reply_id is not None else None
        out[answer.id] = Detail(
            text=comment.text,
            post_text=triage.post_text(publications.get(comment.publication_id))
            if comment.publication_id is not None
            else None,
            replied_in_seconds=seconds(comment.commented_at, verified) if verified else None,
        )
    return out


@dataclass(frozen=True)
class Speed:
    """The median time First Hello's replies confirmed in the last 24 hours took to go
    (``Detail.replied_in_seconds``), from the replies of one realm only: live ones when
    there are any, else demo ones (``data_realm``). None when none was sent."""

    median_seconds: int | None
    replies: int
    data_realm: str | None


@dataclass(frozen=True)
class Today:
    """What First Hello did in the last 24 hours, by what became of each comment."""

    replied: int
    suggested: int
    handed_off: int
    skipped: int
    speed: Speed


async def _speed(session: AsyncSession, brand_id: UUID, since: datetime) -> Speed:
    rows = (
        await session.execute(
            select(
                CommunityComment.commented_at, CommunityReply.verified_at, CommunityReply.data_realm
            )
            .join(FirstHelloAnswer, FirstHelloAnswer.reply_id == CommunityReply.id)
            .join(CommunityComment, CommunityComment.id == FirstHelloAnswer.comment_id)
            .where(
                FirstHelloAnswer.brand_id == brand_id,
                CommunityReply.status == "sent",
                CommunityReply.verified_at >= since,
            )
        )
    ).all()
    return speed_of([(a, b, c) for a, b, c in rows])


def speed_of(rows: Sequence[tuple[datetime, datetime | None, str]]) -> Speed:
    """The median of (message time, reply confirmed, realm) rows, for one realm only."""
    by_realm: dict[str, list[int]] = {}
    for commented_at, verified_at, kept_in in rows:
        if verified_at is not None:
            by_realm.setdefault(kept_in, []).append(seconds(commented_at, verified_at))
    if not by_realm:
        return Speed(None, 0, None)
    realm = "live" if "live" in by_realm else min(by_realm)
    taken = by_realm[realm]
    return Speed(int(statistics.median(taken)), len(taken), realm)


async def today(
    session: AsyncSession, brand_id: UUID, kind: str = KIND, *, speed: Speed | None = None
) -> Today:
    """``speed``: worked out by the kind's own module (reviews: ``mos.reputation.first_hello``);
    comments' is worked out here."""
    since = datetime.now(UTC) - timedelta(hours=24)
    counts = dict(
        (
            await session.execute(
                select(FirstHelloAnswer.status, func.count())
                .where(
                    FirstHelloAnswer.brand_id == brand_id,
                    FirstHelloAnswer.created_at >= since,
                    _of(kind),  # type: ignore[arg-type]
                )
                .group_by(FirstHelloAnswer.status)
            )
        ).all()
    )
    return Today(
        replied=counts.get("replied", 0),
        suggested=counts.get("suggested", 0),
        handed_off=counts.get("handed_off", 0),
        skipped=counts.get("skipped", 0),
        speed=speed if speed is not None else await _speed(session, brand_id, since),
    )
