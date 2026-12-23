"""What became of a broadcast's messages after Meta took them (backlog 6.6.2).

Meta reports each message's status by webhook; until the webhook route is built (6.6.4)
they arrive with the WhatsApp account's sync (resource ``messages``, ``parse.statuses``),
which may bring the same status again. ``ingest`` finds each broadcast message by the key
it went with (its callback data), on the account that sent it, and keeps what is new:

- A message whose answer was lost (``unknown``) went, since Meta reports on it: ``sent``,
  with Meta's id for it. Its delivery is recorded even while its batch is still in flight.
- ``delivered`` and ``read`` move its delivery forward (a message delivered and read at
  once has only a ``read`` status, and was delivered too); ``failed`` keeps Meta's error.
  Nothing moves back.
- Meta's pricing object, on one of its statuses, is kept as given. A message is charged
  once it is delivered and its pricing type is ``regular``: by Meta's confirmed rate for
  the number's country and the category Meta priced it in, on its delivery day
  (``rates.charged``). Without a confirmed rate it is unpriced, never counted as free.
- Error 131050 means the customer stopped the business's marketing messages in WhatsApp:
  it records their opt-out (method ``marketing_stopped``), which suppresses the number for
  the organization. A simulated account never suppresses a number a live contact has.

The audit names counts, never a number.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.sdk import MessageStatus
from mos.connectors.whatsapp_cloud import parse, rates
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.integrations.models import IntegrationAccount
from mos.whatsapp import costs
from mos.whatsapp.broadcasts import CHANNEL, digits
from mos.whatsapp.models import BroadcastMessage, WhatsAppBroadcast, parse_key

RECORDED: Final = "whatsapp.broadcast.statuses_recorded"
STOPPED: Final = 131050
# How far each delivery has come; failed comes only before delivery.
RANK: Final = {None: 0, "delivered": 1, "read": 2}
# A batch skips a contact who opted out or was suppressed since the send was asked.
NOT_REACHABLE: Final = "no longer agrees to WhatsApp messages, or the number is suppressed"


@dataclass
class Ingested:
    changed: int = 0
    unchanged: int = 0
    # Not one of our broadcasts' messages, or not one this account sent.
    unmatched: int = 0
    # Unknown messages Meta reported on, so they went.
    settled: int = 0
    opted_out: int = 0


def _delivery(message: BroadcastMessage, s: MessageStatus) -> bool:
    """Move the delivery forward; True when it changed."""
    if s.status == "failed":
        if message.delivery is not None:
            return False
        message.delivery = "failed"
        message.delivery_error = (
            f"({s.error_code}) {s.error or ''}".strip()[:300] if s.error_code else s.error
        )
        return True
    if s.status not in ("delivered", "read") or message.delivery == "failed":
        return False
    if RANK[s.status] <= RANK.get(message.delivery, 0):
        return False
    message.delivered_at = message.delivered_at or s.at
    if s.status == "read":
        message.read_at = s.at
    message.delivery = s.status
    return True


def _pricing(message: BroadcastMessage, s: MessageStatus) -> bool:
    if message.pricing_type is not None or s.pricing_type is None:
        return False
    message.pricing_type = s.pricing_type[:40]
    message.pricing_category = (s.pricing_category or "")[:20] or None
    return True


def _charge(message: BroadcastMessage, broadcast: WhatsAppBroadcast, phone: str | None) -> bool:
    """What a delivered message costs, once its pricing is known."""
    if (
        message.charge_per_thousand is not None
        or message.pricing_type is None
        or message.delivered_at is None
    ):
        return False
    if message.pricing_type != parse.CHARGED:
        message.charge_per_thousand = 0
        return True
    category = (message.pricing_category or "").upper()
    if phone is None or broadcast.currency is None:
        return False
    found = rates.charged(
        broadcast.currency, digits(phone), category, message.delivered_at.astimezone(UTC).date()
    )
    if found is None:
        return False
    message.charge_per_thousand = found
    return True


async def _stopped(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    message: BroadcastMessage,
    contact: Contact,
    at: datetime,
) -> bool:
    """The customer stopped the business's marketing messages: their opt-out."""
    if contact.phone_hash is None:
        return False
    if account.data_realm != "live" and await contacts.held_by_live_contact(
        session, "phone", contact.phone_hash
    ):
        return False
    await contacts.record_consent(
        session,
        ctx,
        contact,
        contacts.ConsentIn(
            channel=CHANNEL,
            status="opted_out",
            method="marketing_stopped",
            evidence="WhatsApp reported that the customer stopped marketing messages from the"
            " business (131050).",
            occurred_at=min(at, datetime.now(UTC)),
        ),
        methods=("marketing_stopped",),
        source_ref=f"whatsapp-broadcast:{message.broadcast_id}",
    )
    return True


async def ingest(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    statuses: Sequence[MessageStatus],
) -> Ingested:
    """Keep what Meta reports about this account's broadcast messages."""
    out = Ingested()
    broadcasts: dict[UUID, WhatsAppBroadcast | None] = {}
    for s in statuses:
        named = parse_key(s.key)
        if named is None:
            out.unmatched += 1
            continue
        broadcast_id, contact_id = named
        if broadcast_id not in broadcasts:
            found = await session.get(WhatsAppBroadcast, broadcast_id)
            ours = found is not None and found.integration_account_id == account.id
            broadcasts[broadcast_id] = found if ours else None
        broadcast = broadcasts[broadcast_id]
        row = (
            (
                await session.execute(
                    select(BroadcastMessage, Contact)
                    .join(Contact, Contact.id == BroadcastMessage.contact_id)
                    .where(
                        BroadcastMessage.broadcast_id == broadcast_id,
                        BroadcastMessage.contact_id == contact_id,
                    )
                    .with_for_update(of=BroadcastMessage)
                )
            ).first()
            if broadcast is not None
            else None
        )
        if broadcast is None or row is None or row[0].status not in ("sending", "sent", "unknown"):
            out.unmatched += 1
            continue
        message, contact = row
        changed = False
        if message.status == "unknown":
            message.status = "sent"
            message.provider_ref = message.provider_ref or s.platform_message_id[:200]
            message.error = None
            out.settled += 1
            changed = True
        moved = _delivery(message, s)
        changed = _pricing(message, s) or changed
        changed = _charge(message, broadcast, contact.phone) or moved or changed
        if moved and message.delivery == "failed" and s.error_code == STOPPED:
            out.opted_out += int(await _stopped(session, ctx, account, message, contact, s.at))
        if changed:
            out.changed += 1
        else:
            out.unchanged += 1
    await session.flush()
    # What Meta charged so far settles each broadcast's reservation (part 3b).
    await costs.settle_many(session, ctx, [k for k, v in broadcasts.items() if v is not None])
    if statuses:
        await audit.record(
            session,
            ctx,
            RECORDED,
            "integration_account",
            account.id,
            {
                "changed": out.changed,
                "unchanged": out.unchanged,
                "unmatched": out.unmatched,
                "settled": out.settled,
                "opted_out": out.opted_out,
            },
        )
    return out


@dataclass(frozen=True)
class Delivery:
    """A broadcast's messages as Meta reported them, and what they cost."""

    delivered: int
    read: int
    failed: int
    # Taken by Meta, nothing reported after.
    waiting: int
    charged: int
    free: int
    # Charged messages without a confirmed rate: what they cost is not known.
    unpriced: int
    # Rounded up; None while any charged message is unpriced.
    cost_minor: int | None
    # Stopped the business's marketing messages in WhatsApp (131050), or opted out or were
    # suppressed before their batch went (skipped).
    opted_out: int = 0
    # Of those, the ones Meta could not deliver for it (131050): they are in ``failed`` too,
    # and the rest of ``opted_out`` are among the skipped messages.
    stopped: int = 0


async def delivery(session: AsyncSession, broadcast_id: UUID) -> Delivery:
    m = BroadcastMessage
    delivered = m.delivery.in_(("delivered", "read"))
    charged = delivered & (m.pricing_type == parse.CHARGED)
    row = (
        await session.execute(
            select(
                func.count().filter(delivered),
                func.count().filter(m.delivery == "read"),
                func.count().filter(m.delivery == "failed"),
                func.count().filter(m.status == "sent", m.delivery.is_(None)),
                func.count().filter(charged),
                func.count().filter(delivered, m.pricing_type.is_not(None), ~charged),
                func.count().filter(charged, m.charge_per_thousand.is_(None)),
                func.coalesce(func.sum(m.charge_per_thousand).filter(charged), 0),
                func.count().filter(
                    (m.delivery_error.like(f"({STOPPED})%")) | (m.skip_reason == NOT_REACHABLE)
                ),
                func.count().filter(m.delivery_error.like(f"({STOPPED})%")),
            ).where(m.broadcast_id == broadcast_id)
        )
    ).one()
    n_delivered, n_read, n_failed, waiting, n_charged, free, unpriced, per_thousand, out, stop = row
    cost = None if unpriced else -(-int(per_thousand) // 1_000)
    return Delivery(
        int(n_delivered),
        int(n_read),
        int(n_failed),
        int(waiting),
        int(n_charged),
        int(free),
        int(unpriced),
        cost,
        int(out),
        int(stop),
    )
