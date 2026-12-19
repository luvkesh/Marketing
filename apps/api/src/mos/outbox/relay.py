"""Hand pending outbox events to a delivery function, oldest id first, and mark them relayed.

The relay logs in as a member of ``mos_relay`` (migration 0023): it reads every
organization's events and may set ``relayed_at`` once, and nothing else. Delivery is at
least once. A batch is marked in the transaction that read it, after each of its events was
delivered, so a crash or a failed delivery leaves the whole batch pending and it is
delivered again; consumers deduplicate on the event id. Rows are locked with SKIP LOCKED, so
two relays never hold the same event, but consumers must not rely on order between events:
an event whose transaction commits late is delivered after events with later ids.

An event that can never be delivered (``UndeliverableError``: its own content is what
fails, so trying again fails the same way) is set aside instead: marked with the reason in
``relay_error`` (migration 0213) and logged as an error, so it does not hold every later
event of every organization behind it forever. Nothing is lost: the row stays, and the
platform operator who has fixed the cause sends it again (``POST
/admin/v1/events/{id}/redeliver``, ``mos.platform_admin.events``).
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.outbox.models import OutboxEvent

Deliver = Callable[[OutboxEvent], Awaitable[None]]
logger = logging.getLogger("mos.outbox")
MAX_REASON = 300


class UndeliverableError(Exception):
    """This event can never be delivered as it is; delivering it again would fail again."""


def envelope(event: OutboxEvent) -> dict[str, Any]:
    """The published shape (API_SPECIFICATION.md §3), with the event id for deduplication."""
    return {
        "id": str(event.id),
        "eventType": event.event_type,
        "version": event.version,
        "orgId": str(event.organization_id),
        "brandId": str(event.brand_id) if event.brand_id else None,
        "entity": event.entity_type,
        "entityId": str(event.entity_id),
        "occurredAt": event.occurred_at.isoformat(),
        "actor": {"type": event.actor_type, "ref": event.actor_ref},
        "data": event.data,
    }


async def relay_batch(
    maker: async_sessionmaker[AsyncSession], deliver: Deliver, *, limit: int = 100
) -> int:
    """Deliver up to ``limit`` pending events in id order and mark them. Returns how many
    were relayed or set aside. Any other delivery error rolls the batch back and
    propagates."""
    async with maker() as session, session.begin():
        events = (
            await session.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.relayed_at.is_(None))
                .order_by(OutboxEvent.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        set_aside: dict[UUID, str] = {}
        for event in events:
            try:
                await deliver(event)
            except UndeliverableError as exc:
                set_aside[event.id] = str(exc)[:MAX_REASON] or type(exc).__name__
                logger.error(
                    "outbox event set aside: it cannot be delivered",
                    extra={
                        "event_id": str(event.id),
                        "event_type": event.event_type,
                        "organization_id": str(event.organization_id),
                        "reason": set_aside[event.id],
                    },
                )
        delivered = [event.id for event in events if event.id not in set_aside]
        if delivered:
            await session.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id.in_(delivered))
                .values(relayed_at=func.now())
                .execution_options(synchronize_session=False)
            )
        for event_id, reason in set_aside.items():
            await session.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id == event_id)
                .values(relayed_at=func.now(), relay_error=reason)
                .execution_options(synchronize_session=False)
            )
    return len(events)
