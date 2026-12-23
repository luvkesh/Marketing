"""WhatsApp broadcasts (backlog 6.6.2).

Reading broadcasts needs ``brand.read``; their recipients and what sending would find are
about contacts, so they need ``contacts.read``. Writing one needs ``creative.write``. Asking
to send one, or cancelling it, needs ``actions.execute``: one ``whatsapp.broadcast`` request
to the Action Gateway decides the whole broadcast with the most it can cost held in the
budgets, as that person, and the WhatsAppBroadcast workflow sends it in batches.
"""

from dataclasses import asdict
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.community import whatsapp as community_whatsapp
from mos.contacts.models import MAX_TAG
from mos.core.db import tenant_session
from mos.measurement.values import Classification
from mos.whatsapp import broadcasts, costs, statuses
from mos.whatsapp.models import (
    BROADCAST_STATUSES,
    DELIVERIES,
    MAX_TAGS,
    MESSAGE_STATUSES,
    WhatsAppBroadcast,
)

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["whatsapp"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
People = Annotated[BrandScope, Depends(brand_scope("contacts.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Execute = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
IdemKey = Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")]
Tag = Annotated[str, Field(min_length=1, max_length=MAX_TAG)]
BroadcastStatus = Literal[BROADCAST_STATUSES]  # type: ignore[valid-type]
MessageStatus = Literal[MESSAGE_STATUSES]  # type: ignore[valid-type]
Delivery = Literal[DELIVERIES]  # type: ignore[valid-type]


class WhatsAppBroadcastIn(BaseModel):
    name: str = Field(min_length=1, max_length=broadcasts.MAX_NAME)
    template_id: UUID = Field(
        description="A template Meta approved, made here from approved creative."
    )
    audience_tags: list[Tag] = Field(
        default_factory=list,
        max_length=MAX_TAGS,
        description="Contacts with any of these tags; every contact who agreed to WhatsApp"
        " messages if empty.",
    )


class WhatsAppSendIn(BaseModel):
    idempotency_key: IdemKey


class BroadcastCountsOut(BaseModel):
    pending: int
    sending: int
    sent: int
    failed: int
    unknown: int = Field(description="Sent without an answer; never sent again.")
    skipped: int


class BroadcastDeliveryOut(BaseModel):
    """What Meta's status webhooks reported on the messages it took, and what they cost."""

    delivered: int = Field(description="Reached the phone (read ones too).")
    read: int
    failed: int = Field(description="Meta could not deliver them.")
    waiting: int = Field(description="Taken by Meta, nothing reported since.")
    charged: int = Field(description="Delivered and charged by Meta's pricing.")
    free: int = Field(description="Delivered free (inside a customer service window).")
    unpriced: int = Field(description="Charged, without a confirmed rate to price them.")
    cost_minor: int | None = Field(
        description="What the charged messages cost by Meta's rates, in minor units, rounded"
        " up; None while any is unpriced."
    )
    opted_out: int = Field(
        default=0,
        description="Stopped the business's marketing messages (131050), or opted out or"
        " were suppressed before their batch went.",
    )
    stopped: int = Field(
        default=0,
        description="Of ``opted_out``, those Meta could not deliver because the person stopped"
        " the business's marketing messages (131050); they are in ``failed`` too. The rest of"
        " ``opted_out`` are skipped messages.",
    )


class CostValue(BaseModel):
    """An amount of money with how it is known."""

    amount_minor: int | None = Field(description="Minor units; None when unavailable.")
    currency: str
    classification: Classification
    reason: str | None = Field(default=None, description="Why it is unavailable.")


class BroadcastCostOut(BaseModel):
    """What the broadcast costs (backlog 6.6.2 part 3b): the most it could cost, held when
    the send was asked; what Meta charged so far by its confirmed rates; and what the
    budgets count now, which settles to what was charged once no message is open."""

    held: CostValue = Field(description="The most it can cost: every message delivered.")
    charged: CostValue = Field(description="Charged so far: delivered messages priced.")
    counted: CostValue = Field(
        description="What the budgets count now: charged so far, plus the most the messages"
        " still open or without a confirmed rate can cost."
    )
    final: bool = Field(description="No message can still be charged.")
    open: int = Field(description="Messages that may still be delivered and charged.")
    unpriced: int = Field(description="Delivered without a confirmed rate: counted at most.")


class WhatsAppBroadcastOut(BaseModel):
    id: UUID
    brand_id: UUID
    name: str
    template_id: UUID
    integration_account_id: UUID
    template_name: str
    language: str
    category: str
    audience_tags: list[str]
    status: BroadcastStatus
    reason: str | None = Field(description="Why it failed or is waiting.")
    created_by: UUID
    created_at: datetime
    requested_by: UUID | None
    requested_at: datetime | None
    action_request_id: UUID | None = Field(description="The gateway request that decided it.")
    recipient_count: int = Field(description="Contacts chosen when the send was asked.")
    batches: int
    currency: str | None = Field(description="The currency Meta bills the account in.")
    reserved_minor: int | None = Field(
        description="The most it can cost, in minor units, held in the budgets."
    )
    send_until: date | None = Field(description="The last day (UTC) a batch may go.")
    reserved_until: date | None = Field(
        description="The last day (UTC) a message may still be delivered and charged."
    )
    messaging_limit: int | None = Field(
        description="Customers the number may message in 24 hours, as read; None: unlimited."
    )
    finished_at: datetime | None
    data_realm: str
    counts: BroadcastCountsOut | None = None
    delivery: BroadcastDeliveryOut | None = None
    cost: BroadcastCostOut | None = Field(
        default=None, description="Once asked to send: held, charged so far and counted."
    )


class WhatsAppPreflightOut(BaseModel):
    audience: int = Field(description="Contacts it would go to now.")
    unpriced: int = Field(description="Contacts skipped: no rate for their number's country.")
    currency: str
    most_minor: int | None = Field(description="The most it would cost, in minor units.")
    messaging_limit: int | None
    send_until: date
    reserved_until: date
    budget_covers: bool | None = Field(
        None,
        description="Whether an active budget in the currency covers the days it would be"
        " charged on (the gateway refuses it otherwise); null with nothing to send.",
    )
    held_for_stop: int = Field(
        0,
        description="Contacts in the audience held out for now: a message of theirs that may"
        " ask to stop waits for a person, so no batch goes to them until it is decided.",
    )


class BroadcastMessageOut(BaseModel):
    id: UUID
    contact_id: UUID
    phone: str | None
    name: str | None
    status: MessageStatus
    batch: int | None
    provider_ref: str | None
    error: str | None
    skip_reason: str | None
    sent_at: datetime | None
    delivery: Delivery | None = Field(description="What Meta's status webhooks reported.")
    delivered_at: datetime | None
    read_at: datetime | None
    delivery_error: str | None
    pricing_type: str | None = Field(description="Meta's pricing type, as given.")
    pricing_category: str | None
    charge_per_thousand: int | None = Field(
        description="What it cost by Meta's rates, in minor units per 1,000; 0 when free."
    )


def _cost(row: WhatsAppBroadcast, found: costs.Summary) -> dict[str, Any] | None:
    if row.currency is None or row.reserved_minor is None:
        return None
    money = {"currency": row.currency}
    charged: dict[str, Any] = {**money, "amount_minor": found.charged_minor}
    if found.charged_minor is None:
        charged |= {
            "classification": "unavailable",
            "reason": f"{found.unpriced} delivered without a confirmed rate",
        }
    elif found.charged == 0 and found.open > 0:
        # Nothing reported yet: unknown, not zero (it is zero only once Meta has said so).
        charged |= {
            "amount_minor": None,
            "classification": "unavailable",
            "reason": "Meta has not reported on these messages yet",
        }
    else:
        charged["classification"] = "calculated"
    counted: dict[str, Any] = {**money, "amount_minor": found.most_minor}
    if found.most_minor is None:
        counted |= {"classification": "unavailable", "reason": "a recipient's number is erased"}
    else:
        exact = found.final and not found.unpriced
        counted["classification"] = "calculated" if exact else "estimated"
    return {
        "held": {**money, "amount_minor": row.reserved_minor, "classification": "estimated"},
        "charged": charged,
        "counted": counted,
        "final": found.final,
        "open": found.open,
        "unpriced": found.unpriced,
    }


async def _full(session: AsyncSession, row: WhatsAppBroadcast) -> dict[str, Any]:
    out = _out(
        row, await broadcasts.counts(session, row.id), await statuses.delivery(session, row.id)
    )
    out["cost"] = _cost(row, await costs.of_broadcast(session, row))
    return out


def _out(
    row: WhatsAppBroadcast,
    counts: dict[str, int] | None = None,
    delivery: statuses.Delivery | None = None,
) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "name": row.name,
        "template_id": row.template_id,
        "integration_account_id": row.integration_account_id,
        "template_name": row.template_name,
        "language": row.language,
        "category": row.category,
        "audience_tags": list(row.audience_tags),
        "status": row.status,
        "reason": row.reason,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "requested_by": row.requested_by,
        "requested_at": row.requested_at,
        "action_request_id": row.action_request_id,
        "recipient_count": row.recipient_count,
        "batches": row.batches,
        "currency": row.currency,
        "reserved_minor": row.reserved_minor,
        "send_until": row.send_until,
        "reserved_until": row.reserved_until,
        "messaging_limit": row.messaging_limit,
        "finished_at": row.finished_at,
        "data_realm": row.data_realm,
        "counts": counts,
        "delivery": asdict(delivery) if delivery is not None else None,
    }


@router.get("/brands/{brand_id}/whatsapp-broadcasts", response_model=list[WhatsAppBroadcastOut])
async def list_whatsapp_broadcasts(
    s: Read,
    maker: Maker,
    status: Annotated[BroadcastStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await broadcasts.listed(session, s.brand_id, status, limit, offset)
        return [_out(r) for r in rows]


@router.post(
    "/brands/{brand_id}/whatsapp-broadcasts", response_model=WhatsAppBroadcastOut, status_code=201
)
async def create_whatsapp_broadcast(body: WhatsAppBroadcastIn, s: Write, maker: Maker) -> Any:
    """Writes a draft. 409 ``template_not_approved``; 422 ``template_not_ours``,
    ``category_not_sent``, ``not_whatsapp``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await broadcasts.create(
            session,
            s.ctx,
            s.brand_id,
            broadcasts.BroadcastIn(
                name=body.name, template_id=body.template_id, audience_tags=list(body.audience_tags)
            ),
        )
        return await _full(session, row)


@router.get(
    "/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}", response_model=WhatsAppBroadcastOut
)
async def get_whatsapp_broadcast(broadcast_id: UUID, s: Read, maker: Maker) -> Any:
    """With its recipients counted by status."""
    async with tenant_session(s.ctx, maker) as session:
        row = await broadcasts.get(session, s.brand_id, broadcast_id)
        return await _full(session, row)


@router.get(
    "/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}/preflight",
    response_model=WhatsAppPreflightOut,
)
async def preflight_whatsapp_broadcast(broadcast_id: UUID, s: People, maker: Maker) -> Any:
    """What sending it now would find: whom it reaches, the most it would cost and the days
    it would be sent and charged on."""
    async with tenant_session(s.ctx, maker) as session:
        row = await broadcasts.get(session, s.brand_id, broadcast_id)
        found = await broadcasts.preflight(session, s.ctx, row)
        return {
            "audience": len(found.recipients),
            "unpriced": len(found.unpriced),
            "currency": found.business.currency,
            "most_minor": found.most_minor,
            "messaging_limit": found.business.messaging_limit,
            "send_until": found.send_until,
            "reserved_until": found.reserved_until,
            "budget_covers": await broadcasts.budget_covers(session, row, found),
            "held_for_stop": len(
                await community_whatsapp.waiting_stops(session, row.brand_id, found.recipients)
            ),
        }


@router.post(
    "/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}/send",
    response_model=WhatsAppBroadcastOut,
    status_code=202,
)
async def send_whatsapp_broadcast(
    broadcast_id: UUID, body: WhatsAppSendIn, s: Execute, maker: Maker, response: Response
) -> Any:
    """Chooses the recipients (contacts who agreed to WhatsApp messages, not suppressed, in
    a country with a known rate), reserves the most it can cost and asks the Action Gateway
    once, as this person: ``queued`` (allowed), ``awaiting_approval``, or still ``draft``
    with the reason when refused (a budget it would pass, say): nothing is held, and it
    can be sent again once the controls allow it. The WhatsAppBroadcast workflow then
    sends it in batches. 409 ``already_sent``, ``template_not_approved``,
    ``template_changed``, ``account_not_connected``; 422 ``no_recipients``,
    ``too_many_recipients``. The same key returns it again (200)."""
    async with tenant_session(s.ctx, maker) as session:
        done = await broadcasts.request_send(
            session,
            s.ctx,
            s.brand_id,
            broadcast_id,
            body.idempotency_key,
            held=community_whatsapp.waiting_stops,
        )
        out = await _full(session, done.broadcast)
    if not done.created:
        response.status_code = 200
    return out


@router.post(
    "/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}/cancel",
    response_model=WhatsAppBroadcastOut,
)
async def cancel_whatsapp_broadcast(broadcast_id: UUID, s: Execute, maker: Maker) -> Any:
    """Stops it: recipients not reached yet are skipped (a batch already with Meta is not
    called back). 409 ``not_cancellable`` once it is sent, failed or cancelled."""
    async with tenant_session(s.ctx, maker) as session:
        row = await broadcasts.cancel(session, s.ctx, s.brand_id, broadcast_id)
        return await _full(session, row)


@router.get(
    "/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}/messages",
    response_model=list[BroadcastMessageOut],
)
async def list_broadcast_messages(
    broadcast_id: UUID,
    s: People,
    maker: Maker,
    status: Annotated[MessageStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    """Its recipients in the order they are sent."""
    async with tenant_session(s.ctx, maker) as session:
        row = await broadcasts.get(session, s.brand_id, broadcast_id)
        found = await broadcasts.messages(session, row.id, status, limit, offset)
        return [
            {
                "id": m.message.id,
                "contact_id": m.message.contact_id,
                "phone": m.phone,
                "name": m.name,
                "status": m.message.status,
                "batch": m.message.batch,
                "provider_ref": m.message.provider_ref,
                "error": m.message.error,
                "skip_reason": m.message.skip_reason,
                "sent_at": m.message.sent_at,
                "delivery": m.message.delivery,
                "delivered_at": m.message.delivered_at,
                "read_at": m.message.read_at,
                "delivery_error": m.message.delivery_error,
                "pricing_type": m.message.pricing_type,
                "pricing_category": m.message.pricing_category,
                "charge_per_thousand": m.message.charge_per_thousand,
            }
            for m in found
        ]
