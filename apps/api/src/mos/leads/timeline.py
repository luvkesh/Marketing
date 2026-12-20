"""One contact's timeline: what the brand and the person did, newest first.

Read from the records each module already keeps, never stored again: when the contact was
added, their consent events, the brand's emails and WhatsApp broadcasts to them and what
became of each, the WhatsApp messages they sent and the brand's replies, the bookings they
started (``checkout``) and their orders. Orders carry no contact: they are matched by the
customer reference of the contact's email address or phone number (``contact_orders``), so
an order named only by the brand's own customer id is not on it.

Each source gives at most ``limit`` of its newest items, and the merged list is cut to
``limit``: an older item may be missing when one source is busy, never a newer one. Every
item names its source record (``ref``) and, for orders and bookings, its amount as integer
minor units with its currency. Demo records reach only demo contacts and live ones only
live contacts.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce.models import Checkout, CustomerOrder
from mos.community.models import CommunityComment, CommunityReply
from mos.community.whatsapp import CHANNEL, CONTACT
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.email.models import CampaignMessage, EmailCampaign, MessageEvent
from mos.leads.service import contact_orders
from mos.whatsapp.models import BroadcastMessage, WhatsAppBroadcast

MAX_ITEMS = 200
Kind = Literal[
    "contact_added",
    "consent",
    "email",
    "email_event",
    "whatsapp_broadcast",
    "whatsapp_message",
    "whatsapp_reply",
    "checkout",
    "order",
]
SOURCE_WORDS = {
    "manual": "added by a person",
    "import": "imported from a file",
    "form": "signed up through a form",
    "whatsapp": "first message came in on WhatsApp",
}
METHOD_WORDS = {
    "manual": "recorded by a person",
    "import": "from an imported file",
    "form": "through a sign-up form",
    "double_opt_in": "confirmed by a link",
    "unsubscribe": "by the unsubscribe link",
    "whatsapp_stop": "by a WhatsApp stop message",
    "marketing_stopped": "by stopping marketing messages in WhatsApp",
}
EMAIL_STATUS = {
    "pending": "Email waiting to send",
    "sending": "Email sending",
    "sent": "Email sent",
    "failed": "Email failed",
    "unknown": "Email sent, outcome not yet confirmed",
    "skipped": "Email not sent",
}
EMAIL_EVENT = {
    "delivery": "Email delivered",
    "bounce": "Email bounced",
    "complaint": "Marked the email as spam",
    "unsubscribe": "Unsubscribed from emails",
}
WHATSAPP_STATUS = {
    "pending": "WhatsApp message waiting to send",
    "sending": "WhatsApp message sending",
    "sent": "WhatsApp message sent",
    "failed": "WhatsApp message failed",
    "unknown": "WhatsApp message sent, outcome not yet confirmed",
    "skipped": "WhatsApp message not sent",
}
WHATSAPP_DELIVERY = {
    "delivered": "WhatsApp message delivered",
    "read": "Read the WhatsApp message",
    "failed": "WhatsApp message not delivered",
}
CHECKOUT_STATUS = {
    "open": "Started a booking",
    "recovered": "Started a booking, finished later",
    "expired": "Started a booking, did not finish",
}


@dataclass(frozen=True)
class Item:
    at: datetime
    kind: Kind
    title: str
    detail: str | None = None
    channel: str | None = None
    status: str | None = None
    ref_type: str | None = None
    ref_id: UUID | None = None
    value_minor: int | None = None
    currency: str | None = None


@dataclass(frozen=True)
class OrderTotal:
    """A contact's orders in one currency (never added across currencies)."""

    currency: str
    orders: int
    gross_minor: int
    refunded_minor: int
    first_at: datetime
    last_at: datetime

    @property
    def net_minor(self) -> int:
        return self.gross_minor - self.refunded_minor


@dataclass
class Timeline:
    items: list[Item]
    orders: list[OrderTotal] = field(default_factory=list)
    # Whether orders could be matched at all: False before any order named a customer.
    orders_matchable: bool = True


def _cut(text: str | None, n: int = 160) -> str | None:
    if text is None:
        return None
    one = " ".join(text.split())
    return one if len(one) <= n else f"{one[: n - 1]}…"


def _totals(orders: Sequence[CustomerOrder]) -> list[OrderTotal]:
    by: dict[str, list[CustomerOrder]] = {}
    for order in orders:
        by.setdefault(order.currency, []).append(order)
    return [
        OrderTotal(
            currency=currency,
            orders=len(rows),
            gross_minor=sum(o.value_minor for o in rows),
            refunded_minor=sum(o.refunded_minor for o in rows),
            first_at=min(o.ordered_at for o in rows),
            last_at=max(o.ordered_at for o in rows),
        )
        for currency, rows in sorted(by.items())
    ]


async def of_contact(
    session: AsyncSession,
    contact: Contact,
    order_key: bytes | None,
    *,
    limit: int = 100,
) -> Timeline:
    limit = max(1, min(limit, MAX_ITEMS))
    brand_id = contact.brand_id
    items: list[Item] = [
        Item(
            contact.created_at,
            "contact_added",
            "Became a contact",
            SOURCE_WORDS.get(contact.source, contact.source),
            ref_type="contact",
            ref_id=contact.id,
        )
    ]

    for event in (await contacts.history(session, contact))[:limit]:
        agreed = event.status == "opted_in"
        where = "email" if event.channel == "email" else "WhatsApp"
        items.append(
            Item(
                event.occurred_at,
                "consent",
                f"Agreed to marketing on {where}" if agreed else f"Stopped marketing on {where}",
                METHOD_WORDS.get(event.method, event.method),
                channel=event.channel,
                status=event.status,
                ref_type="consent_event",
                ref_id=event.id,
            )
        )

    emails = await session.execute(
        select(CampaignMessage, EmailCampaign.name)
        .join(EmailCampaign, EmailCampaign.id == CampaignMessage.campaign_id)
        .where(CampaignMessage.brand_id == brand_id, CampaignMessage.contact_id == contact.id)
        .order_by(CampaignMessage.created_at.desc(), CampaignMessage.id.desc())
        .limit(limit)
    )
    email_rows = list(emails)
    for message, name in email_rows:
        items.append(
            Item(
                message.sent_at or message.created_at,
                "email",
                EMAIL_STATUS.get(message.status, message.status),
                _cut(name if message.status != "skipped" else f"{name}: {message.skip_reason}"),
                channel="email",
                status=message.status,
                ref_type="email_campaign",
                ref_id=message.campaign_id,
            )
        )
    names = {m.id: (m.campaign_id, n) for m, n in email_rows}
    if names:
        for mail_event in await session.scalars(
            select(MessageEvent)
            .where(MessageEvent.message_id.in_(list(names)))
            .order_by(MessageEvent.occurred_at.desc(), MessageEvent.id.desc())
            .limit(limit)
        ):
            campaign_id, name = names[mail_event.message_id]
            detail = (
                name
                if mail_event.bounce_type is None
                else f"{name} ({mail_event.bounce_type} bounce)"
            )
            items.append(
                Item(
                    mail_event.occurred_at,
                    "email_event",
                    EMAIL_EVENT.get(mail_event.kind, mail_event.kind),
                    _cut(detail),
                    channel="email",
                    status=mail_event.kind,
                    ref_type="email_campaign",
                    ref_id=campaign_id,
                )
            )

    broadcasts = await session.execute(
        select(BroadcastMessage, WhatsAppBroadcast.name)
        .join(WhatsAppBroadcast, WhatsAppBroadcast.id == BroadcastMessage.broadcast_id)
        .where(BroadcastMessage.brand_id == brand_id, BroadcastMessage.contact_id == contact.id)
        .order_by(BroadcastMessage.created_at.desc(), BroadcastMessage.id.desc())
        .limit(limit)
    )
    for wa, wa_name in broadcasts:
        detail = wa_name if wa.status != "skipped" else f"{wa_name}: {wa.skip_reason}"
        items.append(
            Item(
                wa.sent_at or wa.created_at,
                "whatsapp_broadcast",
                WHATSAPP_STATUS.get(wa.status, wa.status),
                _cut(detail),
                channel="whatsapp",
                status=wa.status,
                ref_type="whatsapp_broadcast",
                ref_id=wa.broadcast_id,
            )
        )
        if wa.delivery is not None:
            at = wa.read_at or wa.delivered_at or wa.sent_at or wa.created_at
            items.append(
                Item(
                    at,
                    "whatsapp_broadcast",
                    WHATSAPP_DELIVERY[wa.delivery],
                    _cut(wa_name if wa.delivery_error is None else wa.delivery_error),
                    channel="whatsapp",
                    status=wa.delivery,
                    ref_type="whatsapp_broadcast",
                    ref_id=wa.broadcast_id,
                )
            )

    comments = list(
        await session.scalars(
            select(CommunityComment)
            .where(
                CommunityComment.brand_id == brand_id,
                CommunityComment.channel == CHANNEL,
                CommunityComment.author_ref == f"{CONTACT}{contact.id}",
            )
            .order_by(CommunityComment.commented_at.desc(), CommunityComment.id.desc())
            .limit(limit)
        )
    )
    for comment in comments:
        items.append(
            Item(
                comment.commented_at,
                "whatsapp_message",
                "Sent a WhatsApp message",
                _cut(comment.text),
                channel="whatsapp",
                status=comment.status,
                ref_type="community_comment",
                ref_id=comment.id,
            )
        )
    if comments:
        for reply in await session.scalars(
            select(CommunityReply)
            .where(
                CommunityReply.comment_id.in_([c.id for c in comments]),
                CommunityReply.status == "sent",
            )
            .order_by(CommunityReply.created_at.desc(), CommunityReply.id.desc())
            .limit(limit)
        ):
            items.append(
                Item(
                    reply.verified_at or reply.created_at,
                    "whatsapp_reply",
                    "The brand replied on WhatsApp",
                    _cut(reply.text),
                    channel="whatsapp",
                    status=reply.status,
                    ref_type="community_comment",
                    ref_id=reply.comment_id,
                )
            )

    for checkout in await session.scalars(
        select(Checkout)
        .where(
            Checkout.brand_id == brand_id,
            Checkout.contact_id == contact.id,
            Checkout.data_realm == contact.data_realm,
        )
        .order_by(Checkout.started_at.desc(), Checkout.id.desc())
        .limit(limit)
    ):
        items.append(
            Item(
                checkout.started_at,
                "checkout",
                CHECKOUT_STATUS.get(checkout.status, checkout.status),
                _cut(checkout.summary),
                status=checkout.status,
                ref_type="checkout",
                ref_id=checkout.id,
                value_minor=checkout.value_minor,
                currency=checkout.currency,
            )
        )

    orders = (await contact_orders(session, brand_id, order_key, [contact]))[contact.id]
    for order in orders[:limit]:
        refunded = order.refunded_minor
        status = (
            "refunded"
            if refunded and refunded >= order.value_minor
            else "part_refunded"
            if refunded
            else "paid"
        )
        items.append(
            Item(
                order.ordered_at,
                "order",
                "Placed an order",
                None,
                status=status,
                ref_type="customer_order",
                ref_id=order.id,
                value_minor=order.value_minor,
                currency=order.currency,
            )
        )

    items.sort(key=lambda i: (i.at, i.kind), reverse=True)
    return Timeline(items[:limit], _totals(orders), order_key is not None)
