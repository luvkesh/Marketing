from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.outbox.models import OutboxEvent


async def emit(
    session: AsyncSession,
    ctx: OrgContext,
    event_type: str,
    entity_type: str,
    entity_id: UUID,
    data: dict[str, Any],
    *,
    brand_id: UUID | None = None,
    version: int = 1,
) -> OutboxEvent:
    """Record an event in the caller's transaction: it exists exactly when the change does."""
    event = OutboxEvent(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        event_type=event_type,
        version=version,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_type=ctx.actor_type,
        actor_ref=str(ctx.actor_id) if ctx.actor_id else None,
        data=data,
    )
    session.add(event)
    await session.flush()
    return event
