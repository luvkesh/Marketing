"""Event delivery as the operator sees it: how far behind the relay is, which events it set
aside, and sending one of those again. Sessions come from the platform role's session maker
(``mos_platform``, migration 0216)."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext, set_tenant
from mos.core.errors import ProblemError, not_found
from mos.outbox.models import OutboxEvent

MAX_LISTED = 200


@dataclass(frozen=True)
class Delivery:
    # Events written and not yet delivered, and when the oldest of them was written.
    pending: int
    oldest_pending_at: datetime | None
    # How long that oldest event has waited, by the database's clock.
    lag_seconds: float | None
    set_aside_total: int
    # Newest first, at most ``MAX_LISTED``.
    set_aside: list[OutboxEvent]


async def delivery(session: AsyncSession) -> Delivery:
    pending, oldest, lag = (
        await session.execute(
            select(
                func.count(),
                func.min(OutboxEvent.occurred_at),
                func.extract("epoch", func.now() - func.min(OutboxEvent.occurred_at)),
            ).where(OutboxEvent.relayed_at.is_(None))
        )
    ).one()
    aside = OutboxEvent.relay_error.is_not(None)
    total = await session.scalar(select(func.count()).select_from(OutboxEvent).where(aside))
    listed = await session.scalars(
        select(OutboxEvent).where(aside).order_by(OutboxEvent.id.desc()).limit(MAX_LISTED)
    )
    return Delivery(
        pending=int(pending),
        oldest_pending_at=oldest,
        lag_seconds=max(float(lag), 0.0) if lag is not None else None,
        set_aside_total=int(total or 0),
        set_aside=list(listed),
    )


async def redeliver(session: AsyncSession, event_id: UUID, *, reason: str, admin: str) -> None:
    """Return an event the relay set aside to pending, so the relay delivers it on its next
    pass (and sets it aside again if its cause was not fixed). Recorded in the event's
    organization's audit log as the platform."""
    event = await session.get(OutboxEvent, event_id)
    if event is None:
        raise not_found("event")
    if event.relay_error is None:
        raise ProblemError(409, "not_set_aside", "this event was not set aside")
    error = event.relay_error
    # The change and the audit entry are made within the organization's scope (RLS).
    await set_tenant(session, event.organization_id, None)
    await session.execute(
        update(OutboxEvent)
        .where(OutboxEvent.id == event_id, OutboxEvent.relay_error.is_not(None))
        .values(relayed_at=None, relay_error=None)
        .execution_options(synchronize_session=False)
    )
    ctx = OrgContext(org_id=event.organization_id, actor_type="platform", actor_id=None)
    await audit.record(
        session,
        ctx,
        "outbox.event_redelivered",
        "outbox_event",
        event_id,
        {"reason": reason, "admin": admin, "event_type": event.event_type, "relay_error": error},
    )
