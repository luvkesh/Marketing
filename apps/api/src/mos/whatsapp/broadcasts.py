"""WhatsApp broadcasts (backlog 6.6.2): an approved template sent to the brand's contacts
who agreed to WhatsApp messages, the most it can cost reserved before anything goes.

A broadcast is one of the brand's templates that Meta approved and that was made in the
product from approved creative (``mos.whatsapp.templates``; one made in WhatsApp Manager
never passed the product's review, so it is not broadcast), and an audience: the contacts
whose newest WhatsApp consent is an opt-in, with one of its tags (all of them with no
tags), not suppressed. A person with ``creative.write`` writes it as a draft.

A person with ``actions.execute`` asks to send it. The recipients are chosen then, of the
template's realm, and the most it can cost is computed in code from Meta's rates
(``mos.connectors.whatsapp_cloud.rates``) for each recipient's country in the currency the
account is billed in: every message delivered, each at its dearest rate on the days it may
be charged. A contact in a country without a rate is skipped, never sent. The days are UTC:
from today to the last day a batch may go, paced by the account's messaging limit (one day
more than the limit needs, for its moving 24 hours, and the days its approval may stay
open, so one approved late still has its sending days, t5-03), and on to the last day Meta
may still
deliver a message (``DELIVERY_DAYS``, the templates' default time-to-live), since a message
is charged when delivered. One ``whatsapp.broadcast`` gateway request decides it with that
spend (``payload["spend"]``, held in every enclosing budget), as that person; an agent's
first broadcast on a number always waits for a person (``first_spend``). The
WhatsAppBroadcast workflow then sends it in batches (``mos.whatsapp.broadcasting``).

The payload and the audit name counts, never a phone number: the numbers reach the
connector worker only for each batch's call.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from math import ceil
from typing import Any, Final, cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.budget import exposure as budget_exposure
from mos.budget import ledger
from mos.connectors.sdk import Account, Connector, WhatsAppBusinessRead, WhatsAppConnector
from mos.connectors.whatsapp_cloud import rates
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative.models import ChannelAdaptation
from mos.governance import service as gateway
from mos.governance.approvals import APPROVAL_TTL
from mos.integrations import service as integrations
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.outbox import service as outbox
from mos.planning.models import CalendarEntry
from mos.plans import features
from mos.whatsapp import costs, templates
from mos.whatsapp.models import (
    BROADCAST_IN_FLIGHT,
    MAX_CONTACT_IDS,
    MAX_RECIPIENTS,
    MAX_TAGS,
    MESSAGE_STATUSES,
    BroadcastMessage,
    WhatsAppBroadcast,
    WhatsAppTemplate,
)

ACTION: Final = "whatsapp.broadcast"
DEPARTMENT: Final = "organic_social"
CHANNEL: Final = "whatsapp"
QUEUED: Final = "whatsapp.broadcast.queued"
CANCELLED: Final = "whatsapp.broadcast.cancelled"
MAX_NAME: Final = 200
# Meta keeps trying to deliver a template message for its time-to-live, 30 days unless the
# template sets less, and charges it when delivered.
DELIVERY_DAYS: Final = 30
NO_RATE: Final = "no WhatsApp rate is known for the number's country"


# Contacts held out of broadcasts for now (W2-2): the brand's community module answers with
# those whose message that may ask to stop still waits for a person
# (``mos.community.whatsapp.waiting_stops``). Passed in by the callers above this module.
Held = Callable[[AsyncSession, UUID, Sequence[UUID]], Awaitable[set[UUID]]]
HELD_FOR_STOP: Final = "wrote a message that may ask to stop, which still waits for a person"


@dataclass(frozen=True)
class BroadcastIn:
    name: str
    template_id: UUID
    audience_tags: list[str] = field(default_factory=list)
    # Only these contacts (a send planned for named people, mos.recovery); never from a person.
    contact_ids: list[UUID] | None = None


@dataclass(frozen=True)
class Requested:
    broadcast: WhatsAppBroadcast
    created: bool


@dataclass(frozen=True)
class Plan:
    """What sending it now would reserve."""

    business: WhatsAppBusinessRead
    recipients: list[UUID]
    # Contacts in the audience whose number has no rate: skipped, never sent.
    unpriced: list[UUID]
    first_day: date
    send_until: date
    reserved_until: date
    # None when there is nobody to send to.
    most_minor: int | None


def person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person writes and sends broadcasts")
    return ctx.user_id


async def event(
    session: AsyncSession, ctx: OrgContext, row: WhatsAppBroadcast, kind: str, **data: object
) -> None:
    body = {
        "status": row.status,
        "reason": row.reason,
        "template_id": str(row.template_id),
        "integration_account_id": str(row.integration_account_id),
        "recipient_count": row.recipient_count,
        "batches": row.batches,
        **data,
    }
    await audit.record(session, ctx, kind, "whatsapp_broadcast", row.id, body)
    await outbox.emit(session, ctx, kind, "whatsapp_broadcast", row.id, body, brand_id=row.brand_id)


def _tags(values: list[str]) -> list[str]:
    tags = sorted(contacts.tags_of(values))
    if len(tags) > MAX_TAGS:
        raise ProblemError(422, "validation_failed", f"an audience has up to {MAX_TAGS} tags")
    return tags


def _named(ids: list[UUID] | None) -> list[UUID] | None:
    if ids is None:
        return None
    unique = sorted(set(ids))
    if not 1 <= len(unique) <= MAX_CONTACT_IDS:
        raise ProblemError(
            422, "validation_failed", f"a send to named contacts names 1 to {MAX_CONTACT_IDS}"
        )
    return unique


def _name(value: str) -> str:
    text = " ".join(value.split())
    if not text or len(text) > MAX_NAME:
        raise ProblemError(422, "validation_failed", f"the name needs 1 to {MAX_NAME} characters")
    return text


async def template_of(session: AsyncSession, brand_id: UUID, template_id: UUID) -> WhatsAppTemplate:
    """A template the brand may broadcast now: ours, approved by Meta, priced."""
    row = await templates.get(session, brand_id, template_id)
    if row.adaptation_id is None:
        raise ProblemError(
            422,
            "template_not_ours",
            "only a template made here from approved creative is broadcast",
        )
    if not templates.sendable(row):
        raise ProblemError(409, "template_not_approved", f"the template is {row.status}")
    if row.category not in rates.CATEGORIES:
        raise ProblemError(422, "category_not_sent", f"{row.category} templates are not sent")
    return row


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: BroadcastIn
) -> WhatsAppBroadcast:
    await features.require(session, ctx.org_id, "campaigns")
    user = person(ctx)
    template = await template_of(session, brand_id, body.template_id)
    account = await templates.account(session, brand_id, template.integration_account_id)
    row = WhatsAppBroadcast(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        name=_name(body.name),
        template_id=template.id,
        integration_account_id=account.id,
        template_name=template.name,
        language=template.language,
        category=template.category,
        audience_tags=_tags(body.audience_tags),
        contact_ids=_named(body.contact_ids),
        status="draft",
        created_by=user,
        recipient_count=0,
        batches=0,
        data_realm=template.data_realm,
    )
    session.add(row)
    await session.flush()
    await event(session, ctx, row, "whatsapp.broadcast.created")
    return row


async def get(session: AsyncSession, brand_id: UUID, broadcast_id: UUID) -> WhatsAppBroadcast:
    row = await session.get(WhatsAppBroadcast, broadcast_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("WhatsApp broadcast")
    return row


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[WhatsAppBroadcast]:
    stmt = select(WhatsAppBroadcast).where(WhatsAppBroadcast.brand_id == brand_id)
    if status is not None:
        stmt = stmt.where(WhatsAppBroadcast.status == status)
    rows = await session.scalars(
        stmt.order_by(WhatsAppBroadcast.created_at.desc(), WhatsAppBroadcast.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


async def counts(session: AsyncSession, broadcast_id: UUID) -> dict[str, int]:
    rows = await session.execute(
        select(BroadcastMessage.status, func.count())
        .where(BroadcastMessage.broadcast_id == broadcast_id)
        .group_by(BroadcastMessage.status)
    )
    found = {status: n for status, n in rows}
    return {s: found.get(s, 0) for s in MESSAGE_STATUSES}


async def business_of(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    credentials: CredentialAccess | None = None,
) -> WhatsAppBusinessRead:
    async def reading(connector: Connector, acct: Account) -> WhatsAppBusinessRead:
        return await cast("WhatsAppConnector", connector).business(acct)

    return await integrations.read(session, ctx, account, reading, credentials=credentials)


def digits(phone: str) -> str:
    """A contact's number as the Cloud API takes it: digits with the country code."""
    return phone.lstrip("+")


# How many UTC dates later than asked an approval may be decided (48 hours: at most two):
# the sending days start then (t5-03).
APPROVAL_DAYS: Final = ceil(APPROVAL_TTL / timedelta(days=1))


def sending_days(recipients: int, limit: int | None) -> int:
    """Days a batch may go on once approved: as many as the limit needs, and one more for
    its moving 24 hours (other broadcasts of the number count toward it too)."""
    if limit is None:
        return 1
    return ceil(recipients / limit) + 1


async def plan(
    session: AsyncSession,
    ctx: OrgContext,
    row: WhatsAppBroadcast,
    account: IntegrationAccount,
    credentials: CredentialAccess | None = None,
    today: date | None = None,
) -> Plan:
    """The recipients now and the most sending to them can cost."""
    business = await business_of(session, ctx, account, credentials)
    first = today or datetime.now(UTC).date()
    ids = await contacts.reachable_ids(
        session,
        row.brand_id,
        CHANNEL,
        row.audience_tags,
        realm=row.data_realm,
        only=row.contact_ids,
    )
    phones = {
        c.id: digits(c.phone or "")
        for c in await session.scalars(select(Contact).where(Contact.id.in_(ids)))
    }
    recipients = [
        i
        for i in ids
        if rates.per_thousand(business.currency, phones[i], row.category, first) is not None
    ]
    priced = set(recipients)
    unpriced = [i for i in ids if i not in priced]
    # The sending days follow the approval, which may come up to two days later: one asked
    # at 05:00 IST and approved at 09:00 IST, after midnight UTC, still goes (t5-03).
    days = sending_days(len(recipients), business.messaging_limit) + APPROVAL_DAYS
    send_until = first + timedelta(days=days - 1)
    reserved_until = send_until + timedelta(days=DELIVERY_DAYS)
    most = None
    if recipients:
        most = rates.most(
            business.currency,
            [phones[i] for i in recipients],
            row.category,
            first,
            reserved_until,
        )
    return Plan(business, recipients, unpriced, first, send_until, reserved_until, most)


async def _planning_campaign(session: AsyncSession, template: WhatsAppTemplate) -> UUID | None:
    """The planning campaign the creative belongs to, so pausing that campaign stops it."""
    return await session.scalar(
        select(CalendarEntry.campaign_id)
        .join(ChannelAdaptation, ChannelAdaptation.calendar_entry_id == CalendarEntry.id)
        .where(ChannelAdaptation.id == template.adaptation_id)
    )


async def _connected(session: AsyncSession, row: WhatsAppBroadcast) -> IntegrationAccount:
    account = await templates.account(session, row.brand_id, row.integration_account_id)
    if account.status != "connected":
        raise ProblemError(
            409, "account_not_connected", f"the {account.display_name} account is {account.status}"
        )
    return account


async def _same_template(session: AsyncSession, row: WhatsAppBroadcast) -> WhatsAppTemplate:
    template = await template_of(session, row.brand_id, row.template_id)
    if template.category != row.category:
        raise ProblemError(
            409,
            "template_changed",
            f"Meta moved the template to {template.category}; write the broadcast again",
        )
    return template


async def preflight(
    session: AsyncSession,
    ctx: OrgContext,
    row: WhatsAppBroadcast,
    credentials: CredentialAccess | None = None,
) -> Plan:
    """What asking to send it now would find."""
    await _same_template(session, row)
    return await plan(session, ctx, row, await _connected(session, row), credentials)


def _spend(found: Plan) -> dict[str, Any]:
    """The most it can cost, as the gateway reads a spend (``mos.budget.exposure``)."""
    return {
        "currency": found.business.currency,
        "first_day": found.first_day.isoformat(),
        "last_day": found.reserved_until.isoformat(),
        "time_zone": "UTC",
        "total_minor": found.most_minor,
    }


async def budget_covers(session: AsyncSession, row: WhatsAppBroadcast, found: Plan) -> bool | None:
    """Whether an active budget in the account's currency covers the days it would be
    charged on, so the draft can warn before the gateway refuses it; None with nothing to
    send. Only a hint: the gateway decides when it is sent."""
    if found.most_minor is None:
        return None
    template = await _same_template(session, row)
    budgets = await ledger.enclosing(
        session,
        brand_id=row.brand_id,
        channel=CHANNEL,
        campaign_id=await _planning_campaign(session, template),
        exposure=budget_exposure.parse({"spend": _spend(found)}),
        lock=False,
    )
    return bool(budgets)


def refusal_text(reasons: list[dict[str, str]], currency: str) -> str:
    """Why the controls refused a send, in sentences a person reads."""
    said: list[str] = []
    for r in reasons:
        if r.get("code") == "no_budget":
            said.append(
                f"No budget in {currency} covers it yet. Make one on the Budgets page, then"
                " send it again."
            )
            continue
        text = str(r.get("message") or "").strip().rstrip(".")
        if text:
            said.append(f"{text[0].upper()}{text[1:]}.")
    return " ".join(said) or "Your controls did not allow this send."


async def request_send(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    broadcast_id: UUID,
    idempotency_key: str,
    credentials: CredentialAccess | None = None,
    held: Held | None = None,
) -> Requested:
    """Choose the recipients, reserve the most it can cost and ask the gateway once for the
    whole broadcast; the WhatsAppBroadcast workflow sends it. The same key for the same
    broadcast returns it again. With ``held``, the request says how many recipients are held
    out for now (``held_for_stop``), so the approval warns; each batch skips them while held."""
    user = person(ctx)
    existing = await session.scalar(
        select(WhatsAppBroadcast).where(WhatsAppBroadcast.idempotency_key == idempotency_key)
    )
    if existing is not None:
        # A replay answers only for the brand in the path: another brand's broadcast is not
        # found here, as it would be without the key.
        if existing.brand_id != brand_id:
            raise not_found("WhatsApp broadcast")
        if existing.id != broadcast_id:
            raise ProblemError(409, "idempotency_conflict", "this key was used for another send")
        return Requested(existing, created=False)
    row = await session.get(WhatsAppBroadcast, broadcast_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("WhatsApp broadcast")
    if row.status != "draft":
        raise ProblemError(409, "already_sent", f"the broadcast is {row.status}")
    template = await _same_template(session, row)
    account = await _connected(session, row)
    found = await plan(session, ctx, row, account, credentials)
    if not found.recipients or found.most_minor is None:
        why = "no contact in the audience agrees to WhatsApp messages now"
        if found.unpriced:
            why = f"{why} in a country with a known WhatsApp rate"
        raise ProblemError(422, "no_recipients", why)
    if len(found.recipients) > MAX_RECIPIENTS:
        raise ProblemError(
            422, "too_many_recipients", f"a broadcast goes to at most {MAX_RECIPIENTS} contacts"
        )
    spend = _spend(found)
    waiting = len(await held(session, brand_id, found.recipients)) if held is not None else 0
    target: dict[str, Any] = {
        "whatsapp_broadcast_id": str(row.id),
        "integration_account_id": str(account.id),
        "platform": account.platform,
    }
    planned = await _planning_campaign(session, template)
    if planned is not None:
        target["campaign_id"] = str(planned)
    submitted = await gateway.submit(
        session,
        ctx,
        gateway.ActionRequestIn(
            brand_id=brand_id,
            action_type=ACTION,
            department=DEPARTMENT,
            # Per press: a send the controls refused may be asked again once they allow it.
            # The draft is locked and leaves draft once allowed, so it is asked at most once.
            idempotency_key=f"whatsapp-broadcast:{row.id}:{idempotency_key}"[:200],
            payload={
                "whatsapp_broadcast_id": str(row.id),
                "template_name": row.template_name,
                "language": row.language,
                "category": row.category,
                "recipients": len(found.recipients),
                "audience_tags": list(row.audience_tags),
                "send_until": found.send_until.isoformat(),
                "spend": spend,
                **({"held_for_stop": waiting} if waiting else {}),
            },
            channel=CHANNEL,
            target_ref=target,
        ),
        gateway.user_requester(ctx),
        integrations=integrations.AccountIntegrations(),
    )
    asked = submitted.request
    now = datetime.now(UTC)
    if asked.decision == "deny" and row.contact_ids is None:
        # Refused, nothing is held and nobody chosen: it stays a draft with the reason, and
        # can be sent once the controls allow it (a budget made, say). A send another module
        # planned for named people (booking follow-ups) fails instead, below: nobody would
        # press Send on it again.
        row.action_request_id = asked.id
        row.reason = refusal_text(list(asked.reasons), found.business.currency)[:1000]
        await session.flush()
        await event(session, ctx, row, "whatsapp.broadcast.refused")
        return Requested(row, created=True)
    row.reason = None
    row.requested_by = user
    row.requested_at = now
    row.idempotency_key = idempotency_key
    row.action_request_id = asked.id
    row.recipient_count = len(found.recipients)
    row.currency = found.business.currency
    row.reserved_minor = found.most_minor
    row.send_until = found.send_until
    row.reserved_until = found.reserved_until
    row.messaging_limit = found.business.messaging_limit
    row.platform_limit = found.business.platform_limit[:30] or None
    if asked.decision == "deny":
        row.status = "failed"
        row.reason = refusal_text(list(asked.reasons), found.business.currency)[:1000]
        row.finished_at = now
        await session.flush()
        await event(session, ctx, row, "whatsapp.broadcast.failed")
        return Requested(row, created=True)
    row.status = "queued" if asked.decision == "allow" else "awaiting_approval"
    await session.flush()
    session.add_all(
        BroadcastMessage(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            broadcast_id=row.id,
            contact_id=contact_id,
            status="pending",
        )
        for contact_id in found.recipients
    )
    session.add_all(
        BroadcastMessage(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            broadcast_id=row.id,
            contact_id=contact_id,
            status="skipped",
            skip_reason=NO_RATE,
        )
        for contact_id in found.unpriced
    )
    await session.flush()
    await event(
        session,
        ctx,
        row,
        QUEUED,
        decision=asked.decision,
        unpriced=len(found.unpriced),
        reserved_minor=row.reserved_minor,
        currency=row.currency,
    )
    return Requested(row, created=True)


NO_ANSWER: Final = "the attempt that sent it ended before its answer was recorded"


def record(message: BroadcastMessage, status: str, ref: str | None, error: str | None) -> None:
    """A message's outcome from the platform. One Meta already reported on went, whatever
    the answer (``mos.whatsapp.statuses`` may read its status while its batch is in flight)."""
    if status == "unknown" and message.delivery is not None:
        status = "sent"
    message.status = status
    message.provider_ref = ref
    message.error = error[:500] if error else None
    if status in ("sent", "unknown") and message.sent_at is None:
        message.sent_at = datetime.now(UTC)


async def settle_unanswered(session: AsyncSession, row: WhatsAppBroadcast) -> int:
    """Messages left ``sending`` by an attempt that ended before recording the answer: they
    may have gone, so they are unknown and never sent again."""
    left = list(
        await session.scalars(
            select(BroadcastMessage)
            .where(BroadcastMessage.broadcast_id == row.id, BroadcastMessage.status == "sending")
            .order_by(BroadcastMessage.id)
            .with_for_update()
        )
    )
    for message in left:
        record(message, "unknown", None, NO_ANSWER)
    await session.flush()
    return len(left)


async def skip_pending(session: AsyncSession, row: WhatsAppBroadcast, why: str) -> int:
    pending = await session.scalars(
        select(BroadcastMessage)
        .where(BroadcastMessage.broadcast_id == row.id, BroadcastMessage.status == "pending")
        .with_for_update()
    )
    count = 0
    for message in pending:
        message.status = "skipped"
        message.skip_reason = why[:200]
        count += 1
    await session.flush()
    return count


async def cancel(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, broadcast_id: UUID
) -> WhatsAppBroadcast:
    """Stop a broadcast: no batch goes out after this (one already with Meta does)."""
    person(ctx)
    row = await session.get(WhatsAppBroadcast, broadcast_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("WhatsApp broadcast")
    if row.status not in ("draft", *BROADCAST_IN_FLIGHT):
        raise ProblemError(409, "not_cancellable", f"the broadcast is {row.status}")
    await settle_unanswered(session, row)
    skipped = await skip_pending(session, row, "the broadcast was cancelled")
    row.status = "cancelled"
    row.reason = "Cancelled by a person."
    row.finished_at = datetime.now(UTC)
    await session.flush()
    await event(session, ctx, row, CANCELLED, skipped=skipped)
    await costs.settle(session, ctx, row)
    return row


@dataclass(frozen=True)
class MessageRow:
    message: BroadcastMessage
    phone: str | None
    name: str | None


async def messages(
    session: AsyncSession,
    broadcast_id: UUID,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[MessageRow]:
    stmt = (
        select(BroadcastMessage, Contact.phone, Contact.name)
        .join(Contact, Contact.id == BroadcastMessage.contact_id)
        .where(BroadcastMessage.broadcast_id == broadcast_id)
    )
    if status is not None:
        stmt = stmt.where(BroadcastMessage.status == status)
    rows = await session.execute(stmt.order_by(BroadcastMessage.id).limit(limit).offset(offset))
    return [MessageRow(m, phone, name) for m, phone, name in rows]
