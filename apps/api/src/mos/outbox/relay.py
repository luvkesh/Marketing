"""Hand pending outbox events to a delivery function, oldest id first, and mark them relayed.

The relay logs in as a member of ``mos_relay`` (migration 0023): it reads every
organization's events and may set ``relayed_at`` once, and nothing else. Delivery is at
least once. A batch is marked in the transaction that read it, after each of its events was
delivered, so a crash or a failed delivery leaves the whole batch pending and it is
delivered again; consumers deduplicate on the event id. Rows are locked with SKIP LOCKED, so
two relays never hold the same event, but consumers must not rely on order between events:
an event whose transaction commits late is delivered after events with later ids.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.outbox.models import OutboxEvent

Deliver = Callable[[OutboxEvent], Awaitable[None]]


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
    were relayed. Any delivery error rolls the batch back and propagates."""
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
        for event in events:
            await deliver(event)
        if events:
            await session.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id.in_([event.id for event in events]))
                .values(relayed_at=func.now())
                .execution_options(synchronize_session=False)
            )
    return len(events)
