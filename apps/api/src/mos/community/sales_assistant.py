"""The WhatsApp sales assistant: answers customers from the product catalog and hands the
chat to a person when it is not sure.

A person turns it on for a brand (``set_enabled``); it is off until then, and it cannot be
turned on while the catalog is empty or the agent (``d9.sales_assistant``) has no active
version. With it on, each new customer message the WhatsApp sync keeps is considered
(``consider``), by code only:

- a message the escalation rule sent to a person (``escalation_terms@1``), a STOP, a customer
  Meta gives no number for, one who may not be messaged (opted out or on the do-not-contact
  list: no reply could go), a message past the 24-hour window and a chat where a person is
  already needed (an escalated message still open) are left alone: the inbox has them;
- otherwise the newest message of each customer gets one ``sales_assistant_answer``
  (``requested``) and the event that starts the assistant's workflow.

The agent sees the message, the chat so far and the catalog's products (``agent_input``),
never a phone number, and has no tools that act. What becomes of its answer is decided here,
in code (``decide``): it is handed to a person when the assistant asked for one, when the
message is an order, a booking, a complaint or anything else a person handles, when it was
not fully confident, when the answer names an always-human topic, or when an answer about
products cites none. The output checks (``mos.agents.validation``) have already refused an
answer with a figure the cited products do not state, a link, or too many characters.

Nothing is sent from here. An answer that passes becomes a ``whatsapp.reply`` asked of the
Action Gateway in the agent's name (``mos.community.replies``), so the brand's autonomy
level, pauses, policy rules and approvals decide whether it goes out.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import SalesAnswer, SalesAnswerRequest, SalesProduct, SalesTurn
from mos.agents.definition import AgentDefinition
from mos.agents.registry import registry as agent_registry
from mos.audit import service as audit
from mos.catalog.models import Product
from mos.community import messages, replies, whatsapp
from mos.community import service as community
from mos.community.assistant_models import (
    OPEN_ANSWERS,
    SalesAssistantAnswer,
    SalesAssistantSetting,
)
from mos.community.escalation import (
    STOP_TOPIC,
    answer_commits,
    customer_needs_person,
    escalation,
)
from mos.community.models import CommunityComment, CommunityReply
from mos.connectors.sdk import InboundMessage
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.money import to_decimal
from mos.governance import service as governance
from mos.integrations.models import IntegrationAccount
from mos.outbox import service as outbox
from mos.tenancy.models import Brand

AGENT: Final = "d9.sales_assistant"
ACTION: Final = "whatsapp.reply"
# Instagram and Messenger private messages (First Hello part 4, PR 6): a customer who asks
# about the brand's products there is answered by the assistant from the catalog, when
# First Hello answers that platform's private messages.
DM_ACTION: Final = messages.REPLY
DEPARTMENT: Final = "community"
REQUESTED: Final = "whatsapp.assistant_requested"
# The brand's autonomy level from which the assistant's answers are asked of the gateway;
# below it (L1, advisory) they are kept as drafts for a person.
ASK_FROM_LEVEL: Final = 2
# From this level a routine answer goes out without a person (AUTONOMY_POLICY.md §1).
ALONE_FROM_LEVEL: Final = 4
MAX_PRODUCTS: Final = 40
MAX_TURNS: Final = 12
MAX_DESCRIPTION: Final = 1_000
# Messages the assistant reads for a brand in 24 hours (each one costs a run); past it the
# inbox has them as before.
MAX_DAILY: Final = 500
# Intents a person handles whatever the answer says.
PERSON_INTENTS: Final = frozenset({"order_or_booking", "complaint", "other"})
# Letters with their combining marks: Devanagari vowel signs are not ``\w`` in Python, and
# without them "शिमला" would fall apart into pieces shorter than a word.
_WORD: Final = re.compile(r"(?:[^\W\d_]|[\u0900-\u0963\u0970-\u097f])+")
_MIN_WORD: Final = 3


def active_agent(action: str = ACTION) -> AgentDefinition | None:
    """The assistant's active version, if it is delegated ``action`` (``whatsapp.reply``, or
    ``community.message_reply`` for Instagram and Messenger)."""
    agents = agent_registry()
    definition = agents.get(AGENT)
    if definition is None or action not in agents.delegated(definition.ref):
        return None
    return definition


def action_for(channel: str) -> str:
    return DM_ACTION if channel in messages.CHANNELS else ACTION


def level_channel(channel: str) -> str:
    """The channel whose AI level decides the reply: WhatsApp's, or the account's own for a
    private message (an Instagram DM follows Instagram's level)."""
    return replies.gateway_channel(channel)


async def is_on_for(session: AsyncSession, brand_id: UUID, channel: str) -> bool:
    """Whether the assistant may answer on ``channel`` now: its own switch for WhatsApp,
    First Hello's private-message switch for that platform for Instagram and Messenger."""
    if channel in messages.CHANNELS:
        from mos.community import first_hello  # here: it imports this module

        return (await first_hello.switches(session, brand_id)).on(channel)
    setting = await _setting(session, brand_id)
    return setting is not None and setting.enabled


# --- the setting -----------------------------------------------------------------------------


@dataclass(frozen=True)
class State:
    enabled: bool
    # The agent has an active version (it passed its evaluation).
    ready: bool
    products: int
    # The brand's autonomy level for WhatsApp replies.
    level: int
    changed_by: UUID | None
    changed_at: datetime | None

    @property
    def sends_alone(self) -> bool:
        return self.level >= ALONE_FROM_LEVEL


async def _setting(
    session: AsyncSession, brand_id: UUID, *, lock: bool = False
) -> SalesAssistantSetting | None:
    query = select(SalesAssistantSetting).where(SalesAssistantSetting.brand_id == brand_id)
    return await session.scalar(query.with_for_update() if lock else query)


async def _product_count(session: AsyncSession, brand_id: UUID) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(Product)
            .where(Product.brand_id == brand_id, Product.status == "active")
        )
    ) or 0


async def state(session: AsyncSession, brand_id: UUID) -> State:
    row = await _setting(session, brand_id)
    return State(
        enabled=row is not None and row.enabled,
        ready=active_agent() is not None,
        products=await _product_count(session, brand_id),
        level=await governance.resolve_autonomy(
            session, brand_id, DEPARTMENT, whatsapp.CHANNEL, ACTION
        ),
        changed_by=row.changed_by if row else None,
        changed_at=row.changed_at if row else None,
    )


async def set_enabled(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, enabled: bool
) -> State:
    """A person turns the assistant on or off for the brand."""
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person turns the assistant on or off")
    if enabled:
        if active_agent() is None:
            raise ProblemError(
                409,
                "assistant_not_ready",
                "the sales assistant has not passed its evaluation yet",
            )
        if await _product_count(session, brand_id) == 0:
            raise ProblemError(
                409, "no_products", "add your products first: the assistant answers from them"
            )
    row = await _setting(session, brand_id, lock=True)
    before = row.enabled if row is not None else False
    now = datetime.now(UTC)
    if row is None:
        row = SalesAssistantSetting(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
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
    if before and not enabled:
        await stop_waiting_replies(session, ctx, brand_id, NOT_SENT_OFF)
    if before != enabled:
        await audit.record(
            session,
            ctx,
            "sales_assistant.turned_on" if enabled else "sales_assistant.turned_off",
            "sales_assistant_setting",
            row.id,
            {"brand_id": str(brand_id), "before": {"enabled": before}, "enabled": enabled},
        )
    return await state(session, brand_id)


# --- which messages it is given --------------------------------------------------------------


async def ingest(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    sync_run_id: UUID,
    messages: Sequence[InboundMessage],
) -> community.Ingested:
    """Keeps the messages a WhatsApp sync read (``mos.community.whatsapp.ingest``), then gives
    the new ones to the assistant where it is on."""
    result = await whatsapp.ingest(session, ctx, account, sync_run_id, messages)
    await consider(session, ctx, account.brand_id, list(result.added.values()))
    return result


async def consider(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, comment_ids: list[UUID]
) -> list[SalesAssistantAnswer]:
    """Gives the assistant the newest new message of each customer among ``comment_ids``
    (WhatsApp messages just kept), when it is on and the rules in the module docstring let
    it answer. Decided by code; nothing is sent."""
    if not comment_ids:
        return []
    setting = await _setting(session, brand_id)
    if setting is None or not setting.enabled or active_agent() is None:
        return []
    if await _product_count(session, brand_id) == 0:
        return []
    comments = list(
        await session.scalars(
            select(CommunityComment)
            .where(
                CommunityComment.id.in_(comment_ids),
                CommunityComment.brand_id == brand_id,
                CommunityComment.channel == whatsapp.CHANNEL,
                CommunityComment.status == "new",
            )
            .order_by(CommunityComment.commented_at, CommunityComment.id)
        )
    )
    newest: dict[tuple[UUID, str], CommunityComment] = {}
    for comment in comments:
        # A customer who asks for a person, is abusive or wants to cancel or stop gets a
        # person, whatever a model would make of it (escalation.CUSTOMER_RULE).
        asked = customer_needs_person(comment.text)
        if asked is not None:
            await _to_person(session, ctx, comment, asked.because())
        newest[(comment.integration_account_id, comment.author_ref)] = comment
    if not newest:
        return []
    since = datetime.now(UTC) - timedelta(hours=24)
    used = (
        await session.scalar(
            select(func.count())
            .select_from(SalesAssistantAnswer)
            .where(
                SalesAssistantAnswer.brand_id == brand_id,
                SalesAssistantAnswer.created_at >= since,
            )
        )
    ) or 0
    closes = await whatsapp.windows(session, newest.values())
    # No model turn for a customer no reply may go to (W2-5): it would only be handed over.
    stopped = await replies.stopped(session, list(newest.values()))
    now = datetime.now(UTC)
    made: list[SalesAssistantAnswer] = []
    for comment in newest.values():
        if used + len(made) >= MAX_DAILY:
            break
        contact = await whatsapp.author_contact(session, comment)
        if contact is None or contact.phone is None or comment.id in stopped:
            continue
        if closes.get(comment.id) is None or closes[comment.id] <= now:
            continue
        if await _person_needed(session, comment):
            continue
        row = SalesAssistantAnswer(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            comment_id=comment.id,
            status="requested",
            started_by=setting.changed_by,
            product_refs=[],
            checks={},
            data_realm=comment.data_realm,
        )
        session.add(row)
        await session.flush()
        data = {"brand_id": str(brand_id), "comment_id": str(comment.id)}
        await audit.record(
            session, ctx, "sales_assistant.requested", "sales_assistant_answer", row.id, data
        )
        await outbox.emit(
            session, ctx, REQUESTED, "sales_assistant_answer", row.id, data, brand_id=brand_id
        )
        made.append(row)
    return made


async def _to_person(
    session: AsyncSession, ctx: OrgContext, comment: CommunityComment, because: str
) -> None:
    """The message goes to a person by rule (like ``escalation_terms@1``); nothing is sent."""
    if comment.status != "new":
        return
    comment.status = "escalated"
    comment.category = "escalate"
    comment.categorized_by = "rule"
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


async def _person_needed(session: AsyncSession, comment: CommunityComment) -> bool:
    """A person is already needed in this chat: an escalated message of the same customer is
    still open. The assistant stays out until a person has dealt with it."""
    found = await session.scalar(
        select(CommunityComment.id)
        .where(
            CommunityComment.integration_account_id == comment.integration_account_id,
            CommunityComment.author_ref == comment.author_ref,
            CommunityComment.status == "escalated",
        )
        .limit(1)
    )
    return found is not None


# --- what the agent is given -----------------------------------------------------------------


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text) if len(w) >= _MIN_WORD}


def _clip(value: str | None, limit: int) -> str | None:
    if value is None or not value.strip():
        return None
    cleaned = value.strip()
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def price_text(product: Product) -> str | None:
    """The price as the answer checks read it: the currency first ("INR 4999.00")."""
    if product.price_minor is None:
        return None
    return f"{product.currency} {to_decimal(product.price_minor, product.currency)}"


def chosen(products: list[Product], text: str) -> list[Product]:
    """At most ``MAX_PRODUCTS`` products: all of a small catalog, otherwise the ones that
    share the most words with the chat (name, category and description), by name on a tie."""
    ordered = sorted(products, key=lambda p: (p.name.lower(), p.sku))
    if len(ordered) <= MAX_PRODUCTS:
        return ordered
    asked = _words(text)

    def shared(product: Product) -> int:
        about = f"{product.name} {product.category or ''} {product.description or ''}"
        return len(asked & _words(about))

    return sorted(ordered, key=lambda p: -shared(p))[:MAX_PRODUCTS]


async def _conversation(session: AsyncSession, comment: CommunityComment) -> list[SalesTurn]:
    """The chat before this message: the customer's earlier messages and the replies the
    brand sent to them, oldest first, the newest ``MAX_TURNS`` (for a private message, in
    the same chat only)."""
    earlier = list(
        await session.scalars(
            select(CommunityComment)
            .where(
                CommunityComment.integration_account_id == comment.integration_account_id,
                CommunityComment.author_ref == comment.author_ref,
                CommunityComment.id != comment.id,
                CommunityComment.commented_at <= comment.commented_at,
                # A private message's chat is its conversation (``post_ref``).
                CommunityComment.channel == comment.channel,
                CommunityComment.post_ref == comment.post_ref
                if comment.channel in messages.CHANNELS
                else true(),
            )
            .order_by(CommunityComment.commented_at.desc(), CommunityComment.id.desc())
            .limit(MAX_TURNS)
        )
    )
    turns: list[tuple[datetime, int, SalesTurn]] = [
        (c.commented_at, 0, SalesTurn(role="customer", text=c.text[:4_000])) for c in earlier
    ]
    if earlier:
        sent = await session.scalars(
            select(CommunityReply).where(
                CommunityReply.comment_id.in_([c.id for c in earlier]),
                CommunityReply.status == "sent",
            )
        )
        for reply in sent:
            assert reply.verified_at is not None  # noqa: S101 (sent_is_verified)
            turns.append((reply.verified_at, 1, SalesTurn(role="brand", text=reply.text[:4_000])))
    turns.sort(key=lambda t: (t[0], t[1]))
    return [turn for _, _, turn in turns[-MAX_TURNS:]]


def _product(p: Product) -> SalesProduct:
    return SalesProduct(
        ref=p.sku,
        name=p.name,
        category=_clip(p.category, 200),
        description=_clip(p.description, MAX_DESCRIPTION),
        price=price_text(p),
        availability=p.availability,
    )


async def agent_input(session: AsyncSession, row: SalesAssistantAnswer) -> SalesAnswerRequest:
    comment = await session.get(CommunityComment, row.comment_id)
    brand = await session.get(Brand, row.brand_id)
    if comment is None or brand is None:
        raise not_found("message")
    conversation = await _conversation(session, comment)
    products = list(
        await session.scalars(
            select(Product).where(Product.brand_id == row.brand_id, Product.status == "active")
        )
    )
    if not products:
        raise ProblemError(422, "no_products", "The catalog has no products to answer from.")
    said = " ".join([comment.text, *(t.text for t in conversation if t.role == "customer")])
    return SalesAnswerRequest(
        brand_name=brand.name,
        language=brand.default_language,
        message=comment.text,
        conversation=conversation,
        products=[_product(p) for p in chosen(products, said)],
        reply_limit=await _room(session, comment),
        channel=comment.channel,
    )


async def _room(session: AsyncSession, comment: CommunityComment) -> int:
    """The longest answer the platform takes, less the automation notice a private message
    starts with when it needs one (Instagram counts bytes: kept short enough either way)."""
    limit = replies.reply_limit(comment.channel)
    if comment.channel not in messages.CHANNELS:
        return limit
    if await messages.needs_disclosure(session, comment):
        from mos.community import first_hello  # here: it imports this module

        notice = await first_hello.disclosure_for(session, comment.brand_id)
        limit -= replies.reply_length(comment.channel, notice) + 1
    if comment.channel == messages.INSTAGRAM_DM:
        # Bytes, not letters: Hindi takes three bytes a letter.
        limit //= 3
    return max(limit, 100)


# What a customer's private message says when it is about the brand's products: a price or
# availability word, a figure, or a word of a product's name. Decided in code; anything else
# goes to the community manager.
_ASKS: Final = re.compile(
    r"(?<![\w\u0900-\u097f])("
    r"how much|price|prices|cost|costs|rate|rates|fare|fares|available|availability|"
    r"in stock|stock|package|packages|offer|offers|deal|deals|"
    r"कितना|कितने|कीमत|दाम|रेट|उपलब्ध"
    r")(?![\w\u0900-\u097f])|[₹$€£]",
    re.IGNORECASE,
)


def asks_about_products(text: str, products: Sequence[Product]) -> bool:
    """Whether a private message asks about the catalog: the assistant answers it from the
    products, with the same checks as WhatsApp."""
    if _ASKS.search(text):
        return True
    return _named(text, [n for p in products for n in (p.name, p.sku)])


async def consider_messages(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    waiting: Sequence[CommunityComment],
    starter: UUID,
) -> set[UUID]:
    """For First Hello: of the private messages waiting for an answer (the newest of each
    chat, on platforms First Hello answers), the ones about the brand's products go to the
    assistant, which answers from the catalog with WhatsApp's checks. Returns the messages
    it took; the community manager answers the rest. Decided in code; nothing is sent."""
    dms = [c for c in waiting if c.channel in messages.CHANNELS]
    if not dms or active_agent(DM_ACTION) is None:
        return set()
    catalog = list(
        await session.scalars(
            select(Product).where(Product.brand_id == brand_id, Product.status == "active")
        )
    )
    if not catalog:
        return set()
    since = datetime.now(UTC) - timedelta(hours=24)
    used = (
        await session.scalar(
            select(func.count())
            .select_from(SalesAssistantAnswer)
            .where(
                SalesAssistantAnswer.brand_id == brand_id,
                SalesAssistantAnswer.created_at >= since,
            )
        )
    ) or 0
    taken: set[UUID] = set()
    for comment in dms:
        if used + len(taken) >= MAX_DAILY:
            break
        # What waits to be answered: this message and the earlier ones it answers with.
        earlier = " ".join(c.text for c in await messages.earlier(session, comment))
        if not asks_about_products(f"{comment.text} {earlier}", catalog):
            continue
        # A customer who asks for a person or wants to stop is the manager's (it holds).
        if customer_needs_person(comment.text) is not None:
            continue
        row = SalesAssistantAnswer(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            comment_id=comment.id,
            status="requested",
            started_by=starter,
            product_refs=[],
            checks={},
            data_realm=comment.data_realm,
        )
        session.add(row)
        await session.flush()
        data = {"brand_id": str(brand_id), "comment_id": str(comment.id)}
        await audit.record(
            session, ctx, "sales_assistant.requested", "sales_assistant_answer", row.id, data
        )
        await outbox.emit(
            session, ctx, REQUESTED, "sales_assistant_answer", row.id, data, brand_id=brand_id
        )
        taken.add(comment.id)
    return taken


# --- what becomes of its answer --------------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    """``send`` is the routine rule for the answer (AUTONOMY_POLICY.md §3, whatsapp.reply);
    otherwise ``code`` and ``reason`` say why a person answers, in plain words. ``rule`` is
    the word rule that matched, with the words, for the audit log (never shown as is)."""

    send: bool
    code: str | None = None
    reason: str | None = None
    rule: str | None = None


# An answer that cites no product may only be a short pleasantry ("Hi! How can I help?",
# "You're welcome."): it may not state anything about a product, whatever intent the model
# gave it (t4-06: "greeting" must not turn the product rule off).
MAX_PLEASANTRY_WORDS: Final = 25
_CLAIM: Final = re.compile(
    r"(?<![\w\u0900-\u097f])("
    r"in stock|stock|available|availability|sold out|includes?|included|including|price|"
    r"prices|priced|cost|costs|rupees?|rs\.?|inr|package|packages|seats?|rooms?|nights?|"
    r"उपलब्ध|कीमत|दाम|रुपये|रुपए"
    r")(?![\w\u0900-\u097f])|[₹$€£\d]",
    re.IGNORECASE,
)
# Words in product names that say nothing about which product it is.
_GENERIC: Final = frozenset(
    {
        "and",
        "the",
        "for",
        "with",
        "holiday",
        "holidays",
        "trip",
        "trips",
        "tour",
        "tours",
        "package",
        "weekend",
        "night",
        "nights",
        "day",
        "days",
        "beach",
        "stay",
        "break",
        "city",
        "special",
        "plan",
        "pack",
        "offer",
    }
)


def _named(answer: str, names: Sequence[str]) -> bool:
    """Whether the answer names a catalog product by a word of its name or its ref."""
    said = _words(answer)
    lowered = answer.lower()
    return any(name.lower() in lowered or (_words(name) - _GENERIC) & said for name in names)


def decide(
    output: SalesAnswer,
    *,
    message: str = "",
    products: Sequence[SalesProduct] = (),
) -> Decision:
    """Whether the assistant's answer may be asked of the gateway, or a person answers.
    Deterministic: the model's own confidence and intent can only send it to a person.
    ``message`` is the customer's message and ``products`` the catalog it was given: a
    customer who asks for a person, is abusive or wants to cancel or stop gets a person
    (``escalation.CUSTOMER_RULE``), and so does an answer that promises a discount, a free
    thing, a booking, a guarantee or a date (``escalation.ANSWER_RULE``), or that cites no
    product but says something about one."""
    answer = (output.answer or "").strip()
    asked = customer_needs_person(message) if message else None
    if asked is not None:
        return Decision(False, "intent", _CUSTOMER_REASONS[asked.topic], asked.because())
    if output.handoff or not answer:
        why = (output.handoff_reason or "").strip() or "The assistant asked for a person."
        return Decision(False, "assistant_asked", why)
    if output.intent in PERSON_INTENTS:
        return Decision(
            False, "intent", f"A person handles this kind of message ({output.intent})."
        )
    if output.confidence != "high":
        return Decision(
            False, "not_confident", f"The assistant was not sure ({output.confidence})."
        )
    match = escalation(answer)
    if match is not None:
        return Decision(
            False,
            "always_human",
            f"Its answer mentions {match.topic}, which a person handles.",
            match.because(),
        )
    cited = [p for p in products if p.ref in set(output.product_refs)]
    stated = " ".join(f"{p.name} {p.category or ''} {p.description or ''}" for p in cited)
    promise = answer_commits(answer, stated)
    if promise is not None:
        return Decision(
            False,
            "always_human",
            f"Its answer promises {promise.topic}, which only a person may offer.",
            promise.because(),
        )
    if not output.product_refs:
        if output.intent == "product_question":
            return Decision(False, "no_product", "Its answer names no product of the catalog.")
        names = [n for p in products for n in (p.name, p.ref)]
        if (
            len(answer.split()) > MAX_PLEASANTRY_WORDS
            or _CLAIM.search(answer)
            or _named(answer, names)
        ):
            return Decision(
                False,
                "no_product",
                "Its answer says something about a product but cites none of the catalog.",
            )
    return Decision(True)


_CUSTOMER_REASONS: Final = {
    "a request for a person": "The customer asked to talk to a person.",
    "abuse or anger": "The customer sounds upset or abusive: a person answers.",
    STOP_TOPIC: "The customer may want to cancel or stop messages: a person answers.",
}


# --- the workflow's steps ----------------------------------------------------------------------

DRAFT_ONLY: Final = (
    "Your AI controls keep the assistant's answers as drafts for WhatsApp replies: send this "
    "one yourself, or let WhatsApp replies run at a higher level."
)
HANDLED_FIRST: Final = "A person dealt with the message first."
TAKEN_OVER: Final = "A person took the chat over, so the assistant does not answer in it."
WROTE_AGAIN: Final = "The customer wrote again: the newer message is answered instead."
TURNED_OFF: Final = "The assistant was turned off before it answered."
# Before its answer goes (``recheck``): what changed since it was written.
NOT_SENT_OFF: Final = "The assistant was turned off before its answer went, so it was not sent."
PERSON_FIRST: Final = "A person answered the message first, so the assistant's answer was not sent."
WAITING_FOR_PERSON: Final = (
    "The customer is waiting for a person in this chat, so the assistant's answer was not sent."
)
PRODUCT_CHANGED: Final = (
    "A product its answer quotes was changed or taken out of the catalog before it went, "
    "so it was not sent: a person answers."
)
LOWERED: Final = (
    "Your AI controls for WhatsApp replies were set to drafts before it went, so it was not "
    "sent: send it yourself if it is still right."
)
QUOTED: Final = "quoted"
TOO_LONG_WITH_DISCLOSURE: Final = (
    "Its answer is too long for the platform once the chat's automation notice is added."
)
HELD: Final = "A holding message told them a person will reply."
HOLD_LOWERED: Final = (
    "Your AI controls no longer let the assistant's answers go alone: no holding message."
)
HOLD_LATE: Final = "Too late for a holding message (more than 30 seconds): a person answers."


async def _locked(session: AsyncSession, answer_id: UUID) -> SalesAssistantAnswer:
    row = await session.get(SalesAssistantAnswer, answer_id, with_for_update=True)
    if row is None:
        raise not_found("answer")
    return row


async def get(session: AsyncSession, answer_id: UUID) -> SalesAssistantAnswer:
    row = await session.get(SalesAssistantAnswer, answer_id)
    if row is None:
        raise not_found("answer")
    return row


async def _finish(
    session: AsyncSession,
    ctx: OrgContext,
    row: SalesAssistantAnswer,
    status: str,
    reason: str | None,
    now: datetime,
) -> SalesAssistantAnswer:
    row.status = status
    row.reason = reason[:1000] if reason else None
    row.finished_at = now
    await session.flush()
    data = {
        "brand_id": str(row.brand_id),
        "comment_id": str(row.comment_id),
        "status": status,
        "handoff_code": row.handoff_code,
        "reason": row.reason,
        "agent": row.agent_ref,
        "reply_id": str(row.reply_id) if row.reply_id else None,
        "product_refs": list(row.product_refs),
        "checks": list(row.checks.get("issues", [])),
        "rule": row.checks.get("rule"),
    }
    event = f"sales_assistant.{status}"
    await audit.record(session, ctx, event, "sales_assistant_answer", row.id, data)
    await outbox.emit(
        session, ctx, event, "sales_assistant_answer", row.id, data, brand_id=row.brand_id
    )
    return row


async def unwanted(session: AsyncSession, row: SalesAssistantAnswer) -> str | None:
    """Why the message no longer needs the assistant's answer, if so: the assistant was
    turned off, a person (or a rule) dealt with it, or the customer wrote again."""
    comment = await session.get(CommunityComment, row.comment_id)
    if comment is None:
        return HANDLED_FIRST
    if not await is_on_for(session, row.brand_id, comment.channel):
        return TURNED_OFF
    if comment.status != "new":
        return HANDLED_FIRST
    if comment.channel in messages.CHANNELS and await messages.taken_over(session, comment):
        return TAKEN_OVER
    newer = await session.scalar(
        select(CommunityComment.id)
        .where(
            CommunityComment.integration_account_id == comment.integration_account_id,
            CommunityComment.author_ref == comment.author_ref,
            CommunityComment.commented_at > comment.commented_at,
        )
        .limit(1)
    )
    return WROTE_AGAIN if newer is not None else None


async def _quoted_changed(session: AsyncSession, row: SalesAssistantAnswer) -> bool:
    """A product the answer cites is no longer active, or its price is not the one the
    answer was written from."""
    if not row.product_refs:
        return False
    found = {
        p.sku: p
        for p in await session.scalars(
            select(Product).where(
                Product.brand_id == row.brand_id, Product.sku.in_(list(row.product_refs))
            )
        )
    }
    quoted = row.checks.get(QUOTED)
    for ref in row.product_refs:
        product = found.get(ref)
        if product is None or product.status != "active":
            return True
        if isinstance(quoted, dict) and ref in quoted and quoted[ref] != price_text(product):
            return True
    return False


async def recheck(session: AsyncSession, ctx: OrgContext, reply: CommunityReply) -> str | None:
    """Right before the assistant's reply is asked of the gateway or sent (and while it
    waits for an approval): why it must not go now, if so. What was decided when it was
    written may no longer hold: a person answered first or the customer wrote again (the
    newer message is answered instead), the chat now waits for a person, the assistant was
    turned off, a product it quotes changed or left the catalog (a person answers), or the
    brand's level for WhatsApp replies is now drafts only (it becomes a draft). The answer's
    own record says so; the caller fails the reply with the reason. None when it may go."""
    row = await session.scalar(
        select(SalesAssistantAnswer)
        .where(SalesAssistantAnswer.reply_id == reply.id)
        .with_for_update()
    )
    if row is None:
        return None
    now = datetime.now(UTC)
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
    if reply.holding:
        # A holding message never answers the message: the answer stays the person's, and
        # the record stays handed off whatever becomes of it.
        if other is not None or comment.status not in ("new", "escalated"):
            return PERSON_FIRST
        if await messages.taken_over(session, comment) is not None:
            return TAKEN_OVER
        if not await is_on_for(session, row.brand_id, comment.channel):
            return NOT_SENT_OFF
        if await _level(session, row.brand_id, comment.channel) < ALONE_FROM_LEVEL:
            return HOLD_LOWERED
        if now - comment.created_at > messages.HOLD_BY:
            return HOLD_LATE
        return None
    if comment.status != "new" or other is not None:
        await _finish(session, ctx, row, "skipped", PERSON_FIRST, now)
        return PERSON_FIRST
    newer = await session.scalar(
        select(CommunityComment.id)
        .where(
            CommunityComment.integration_account_id == comment.integration_account_id,
            CommunityComment.author_ref == comment.author_ref,
            CommunityComment.commented_at > comment.commented_at,
        )
        .limit(1)
    )
    if newer is not None:
        await _finish(session, ctx, row, "skipped", WROTE_AGAIN, now)
        return WROTE_AGAIN
    if await _person_needed(session, comment):
        await _finish(session, ctx, row, "skipped", WAITING_FOR_PERSON, now)
        return WAITING_FOR_PERSON
    if not await is_on_for(session, row.brand_id, comment.channel):
        await _finish(session, ctx, row, "skipped", NOT_SENT_OFF, now)
        return NOT_SENT_OFF
    if comment.channel in messages.CHANNELS and await messages.taken_over(session, comment):
        await _finish(session, ctx, row, "skipped", TAKEN_OVER, now)
        return TAKEN_OVER
    if await _quoted_changed(session, row):
        await _hand_off(session, ctx, row, "invalid_answer", PRODUCT_CHANGED, now)
        return PRODUCT_CHANGED
    level = await governance.resolve_autonomy(
        session,
        row.brand_id,
        DEPARTMENT,
        level_channel(comment.channel),
        action_for(comment.channel),
    )
    if level < ASK_FROM_LEVEL:
        await _finish(session, ctx, row, "drafted", LOWERED, now)
        return LOWERED
    return None


async def stop_waiting_replies(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    reason: str,
    *,
    comment_id: UUID | None = None,
) -> int:
    """Fails the assistant's replies that have not gone yet (queued or waiting for an
    approval) for the brand, or for one message: the assistant was turned off, or a person
    is answering the message themselves. Their answers are skipped with the reason."""
    query = select(CommunityReply).where(
        CommunityReply.brand_id == brand_id,
        CommunityReply.requested_by_agent.is_not(None),
        CommunityReply.status.in_(("queued", "awaiting_approval")),
    )
    if comment_id is not None:
        # A person answering the message stops any agent's reply to it (First Hello's too).
        query = query.where(CommunityReply.comment_id == comment_id)
    else:
        # Turning the assistant off stops its own replies only, not First Hello's.
        query = query.where(CommunityReply.requested_by_agent.startswith(f"{AGENT}@"))
    rows = list(
        await session.scalars(query.with_for_update().execution_options(populate_existing=True))
    )
    now = datetime.now(UTC)
    for reply in rows:
        await replies.cancel(session, ctx, reply, reason)
        answer = await session.scalar(
            select(SalesAssistantAnswer)
            .where(SalesAssistantAnswer.reply_id == reply.id)
            .with_for_update()
        )
        if answer is not None and answer.status == "replied":
            await _finish(session, ctx, answer, "skipped", reason, now)
        elif answer is None:
            from mos.community import first_hello  # here: it imports this module

            await first_hello.reply_stopped(session, ctx, reply.id, reason)
    return len(rows)


async def start(
    session: AsyncSession, ctx: OrgContext, answer_id: UUID, instance_id: UUID, now: datetime
) -> SalesAssistantAnswer:
    """The workflow takes the message: ``answering``, or ``skipped`` when it no longer needs
    an answer."""
    row = await _locked(session, answer_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the message is already being answered")
    row.workflow_instance_id = instance_id
    why = await unwanted(session, row)
    if why is not None:
        return await _finish(session, ctx, row, "skipped", why, now)
    row.status = "answering"
    await session.flush()
    await audit.record(
        session,
        ctx,
        "sales_assistant.answering",
        "sales_assistant_answer",
        row.id,
        {"brand_id": str(row.brand_id), "workflow_instance_id": str(instance_id)},
    )
    return row


async def _hand_off(
    session: AsyncSession,
    ctx: OrgContext,
    row: SalesAssistantAnswer,
    code: str,
    reason: str,
    now: datetime,
    holding: str | None = None,
) -> SalesAssistantAnswer:
    """A person answers: the message is escalated with the reason, like one the escalation
    rule or the community manager sent to a person. Nothing but the assistant's
    ``holding`` message (``_hold``), in a private message, is sent."""
    comment = await session.get(CommunityComment, row.comment_id, with_for_update=True)
    assert comment is not None  # noqa: S101 (composite FK)
    if comment.status == "new":
        comment.status = "escalated"
        if comment.category is None:
            comment.category = "escalate"
            comment.categorized_by = "agent"
        comment.escalated_because = f"{row.agent_ref or AGENT}: {reason}"[:300]
    # Before the record changes: the holding message's checks read the database.
    held = await _hold(session, ctx, row, comment, holding)
    if held is not None:
        row.reply_id = held
        reason = f"{reason} {HELD}"
    row.handoff_code = code
    return await _finish(session, ctx, row, "handed_off", reason, now)


async def _level(session: AsyncSession, brand_id: UUID, channel: str) -> int:
    return await governance.resolve_autonomy(
        session, brand_id, DEPARTMENT, level_channel(channel), action_for(channel)
    )


async def _hold(
    session: AsyncSession,
    ctx: OrgContext,
    row: SalesAssistantAnswer,
    comment: CommunityComment,
    text: str | None,
) -> UUID | None:
    """The assistant's holding message for an Instagram or Messenger private message it
    hands to a person: its own words for this customer, checked in code as First Hello's
    are (``first_hello.holding_problem``: no figure, link or promise, nothing long), sent
    only when the brand's level lets the assistant's answers go alone, the chat is not
    taken over, no holding message went in this wait, and it is still within 20 seconds of
    the message reaching us. Never a stock sentence: when any of this fails nothing is
    sent, and the person answers. Not on WhatsApp, where nothing changes."""
    from mos.community import first_hello  # here: it imports this module

    if comment.channel not in messages.CHANNELS or first_hello.holding_problem(text) is not None:
        return None
    assert text is not None  # noqa: S101 (holding_problem)
    if datetime.now(UTC) - comment.created_at > messages.HOLD_WITHIN:
        return None
    if await messages.taken_over(session, comment) is not None:
        return None
    if await messages.held_this_wait(session, comment):
        return None
    if await _level(session, row.brand_id, comment.channel) < ALONE_FROM_LEVEL:
        return None
    said = text.strip()
    if await messages.needs_disclosure(session, comment):
        said = f"{await first_hello.disclosure_for(session, row.brand_id)} {said}"
    if replies.reply_length(comment.channel, said) > replies.reply_limit(comment.channel):
        return None
    try:
        async with session.begin_nested():
            asked = await replies.request_as_agent(
                session,
                ctx,
                comment,
                text=said,
                agent_ref=row.agent_ref or AGENT,
                starter=row.started_by,
                idempotency_key=f"sales-assistant-hold:{row.id}",
                holding=True,
            )
    except ProblemError:
        return None
    return asked.reply.id


async def record_invalid(
    session: AsyncSession,
    ctx: OrgContext,
    answer_id: UUID,
    execution_id: UUID,
    agent_ref: str,
    issues: list[str],
    now: datetime,
) -> SalesAssistantAnswer:
    """The assistant's answer failed the output checks (an invented figure, a link, a product
    it was not given): it is not kept, and a person answers."""
    row = await _locked(session, answer_id)
    if row.status not in OPEN_ANSWERS:
        return row
    row.agent_ref = agent_ref
    row.agent_execution_id = execution_id
    row.checks = {"issues": sorted(set(issues))}
    why = await unwanted(session, row)
    if why is not None:
        return await _finish(session, ctx, row, "skipped", why, now)
    found = ", ".join(sorted(set(issues))) or "validation_failed"
    return await _hand_off(
        session, ctx, row, "invalid_answer", f"Its answer failed the checks ({found}).", now
    )


async def record_answer(
    session: AsyncSession,
    ctx: OrgContext,
    answer_id: UUID,
    execution_id: UUID,
    agent_ref: str,
    output: SalesAnswer,
    now: datetime,
) -> SalesAssistantAnswer:
    """Keeps the assistant's valid answer and decides in code what becomes of it: handed to a
    person, kept as a draft (the brand's level is advisory), or asked of the Action Gateway
    as a reply in the agent's name. Nothing is sent from here."""
    row = await _locked(session, answer_id)
    if row.status not in OPEN_ANSWERS:
        return row
    row.agent_ref = agent_ref
    row.agent_execution_id = execution_id
    row.intent = output.intent
    row.confidence = output.confidence
    row.product_refs = list(output.product_refs)
    row.answer = (output.answer or "").strip() or None
    why = await unwanted(session, row)
    if why is not None:
        return await _finish(session, ctx, row, "skipped", why, now)
    comment = await session.get(CommunityComment, row.comment_id)
    assert comment is not None  # noqa: S101 (composite FK)
    catalog = list(await session.scalars(select(Product).where(Product.brand_id == row.brand_id)))
    decision = decide(output, message=comment.text, products=[_product(p) for p in catalog])
    if decision.rule is not None:
        row.checks = {**row.checks, "rule": decision.rule}
    if not decision.send:
        return await _hand_off(
            session,
            ctx,
            row,
            decision.code or "assistant_asked",
            decision.reason or "",
            now,
            holding=output.holding,
        )
    # What it quoted, so a product archived or repriced before the answer goes stops it.
    by_ref = {p.sku: p for p in catalog}
    row.checks = {
        **row.checks,
        QUOTED: {ref: price_text(by_ref[ref]) for ref in row.product_refs if ref in by_ref},
    }
    assert row.answer is not None  # noqa: S101 (decide sends only an answer)
    level = await governance.resolve_autonomy(
        session,
        row.brand_id,
        DEPARTMENT,
        level_channel(comment.channel),
        action_for(comment.channel),
    )
    if level < ASK_FROM_LEVEL:
        return await _finish(session, ctx, row, "drafted", DRAFT_ONLY, now)
    locked = await session.get(CommunityComment, row.comment_id, with_for_update=True)
    assert locked is not None  # noqa: S101 (composite FK)
    said = row.answer
    if locked.channel in messages.CHANNELS and await messages.needs_disclosure(session, locked):
        # Meta's rule: a chat with automation says so (code writes it, with the name).
        from mos.community import first_hello  # here: it imports this module

        said = f"{await first_hello.disclosure_for(session, row.brand_id)} {said}"
        if replies.reply_length(locked.channel, said) > replies.reply_limit(locked.channel):
            return await _hand_off(
                session,
                ctx,
                row,
                "invalid_answer",
                TOO_LONG_WITH_DISCLOSURE,
                now,
                holding=output.holding,
            )
    try:
        async with session.begin_nested():
            asked = await replies.request_as_agent(
                session,
                ctx,
                locked,
                text=said,
                agent_ref=agent_ref,
                starter=row.started_by,
                idempotency_key=f"sales-assistant:{row.id}",
            )
    except ProblemError as problem:
        # The window closed, the account was disconnected: nothing to send any more.
        return await _finish(session, ctx, row, "skipped", f"Not sent: {problem.title}.", now)
    row.reply_id = asked.reply.id
    return await _finish(session, ctx, row, "replied", None, now)


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, answer_id: UUID, reason: str, now: datetime
) -> SalesAssistantAnswer:
    """The assistant could not run: the message waits in the inbox as any other."""
    row = await _locked(session, answer_id)
    if row.status not in OPEN_ANSWERS:
        return row
    return await _finish(session, ctx, row, "failed", reason, now)


# --- reading ---------------------------------------------------------------------------------


async def listed(
    session: AsyncSession, brand_id: UUID, *, comment_id: UUID | None = None, limit: int = 200
) -> list[SalesAssistantAnswer]:
    """Newest first."""
    query = select(SalesAssistantAnswer).where(SalesAssistantAnswer.brand_id == brand_id)
    if comment_id is not None:
        query = query.where(SalesAssistantAnswer.comment_id == comment_id)
    query = query.order_by(SalesAssistantAnswer.created_at.desc(), SalesAssistantAnswer.id.desc())
    return list(await session.scalars(query.limit(limit)))


async def waiting(session: AsyncSession, brand_id: UUID) -> int:
    """Messages the assistant is still reading."""
    return (
        await session.scalar(
            select(func.count())
            .select_from(SalesAssistantAnswer)
            .where(
                SalesAssistantAnswer.brand_id == brand_id,
                SalesAssistantAnswer.status.in_(OPEN_ANSWERS),
            )
        )
    ) or 0
