"""The WhatsApp sales assistant: answers customers from the product catalog and hands the
chat to a person when it is not sure.

A person turns it on for a brand (``set_enabled``); it is off until then, and it cannot be
turned on while the catalog is empty or the agent (``d9.sales_assistant``) has no active
version. With it on, each new customer message the WhatsApp sync keeps is considered
(``consider``), by code only:

- a message the escalation rule sent to a person (``escalation_terms@1``), a STOP, a customer
  Meta gives no number for, a message past the 24-hour window and a chat where a person is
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

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import SalesAnswer, SalesAnswerRequest, SalesProduct, SalesTurn
from mos.agents.definition import AgentDefinition
from mos.agents.registry import registry as agent_registry
from mos.audit import service as audit
from mos.catalog.models import Product
from mos.community import service as community
from mos.community import whatsapp
from mos.community.assistant_models import (
    OPEN_ANSWERS,
    SalesAssistantAnswer,
    SalesAssistantSetting,
)
from mos.community.escalation import escalation
from mos.community.models import CommunityComment, CommunityReply
from mos.community.replies import reply_limit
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
_WORD: Final = re.compile(r"[^\W\d_]{3,}")


def active_agent() -> AgentDefinition | None:
    """The assistant's active version, if it is delegated ``whatsapp.reply``."""
    agents = agent_registry()
    definition = agents.get(AGENT)
    if definition is None or ACTION not in agents.delegated(definition.ref):
        return None
    return definition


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
    now = datetime.now(UTC)
    made: list[SalesAssistantAnswer] = []
    for comment in newest.values():
        if used + len(made) >= MAX_DAILY:
            break
        contact = await whatsapp.author_contact(session, comment)
        if contact is None or contact.phone is None:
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
    return {w.lower() for w in _WORD.findall(text)}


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
    brand sent to them, oldest first, the newest ``MAX_TURNS``."""
    earlier = list(
        await session.scalars(
            select(CommunityComment)
            .where(
                CommunityComment.integration_account_id == comment.integration_account_id,
                CommunityComment.author_ref == comment.author_ref,
                CommunityComment.id != comment.id,
                CommunityComment.commented_at <= comment.commented_at,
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
        products=[
            SalesProduct(
                ref=p.sku,
                name=p.name,
                category=_clip(p.category, 200),
                description=_clip(p.description, MAX_DESCRIPTION),
                price=price_text(p),
                availability=p.availability,
            )
            for p in chosen(products, said)
        ],
        reply_limit=reply_limit(whatsapp.CHANNEL),
    )


# --- what becomes of its answer --------------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    """``send`` is the routine rule for the answer (AUTONOMY_POLICY.md §3, whatsapp.reply);
    otherwise ``code`` and ``reason`` say why a person answers."""

    send: bool
    code: str | None = None
    reason: str | None = None


def decide(output: SalesAnswer) -> Decision:
    """Whether the assistant's answer may be asked of the gateway, or a person answers.
    Deterministic: the model's own confidence and intent can only send it to a person."""
    answer = (output.answer or "").strip()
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
        return Decision(False, "always_human", f"Its answer was held: {match.because()}.")
    if output.intent == "product_question" and not output.product_refs:
        return Decision(False, "no_product", "Its answer names no product of the catalog.")
    return Decision(True)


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
