from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, SmallInteger, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin


class OutboxEvent(IdMixin, Base):
    """One domain event: ``{eventType, version, orgId, brandId, entity, entityId, occurredAt,
    actor, data}``. Append-only for the app; ids are time-ordered (uuid7). The relay
    (``mos_relay`` role) delivers pending events in id order and sets ``relayed_at``."""

    __tablename__ = "outbox_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            ondelete="CASCADE",
        ),
        Index("ix_outbox_event_org_id", "organization_id", "id"),
        Index("ix_outbox_event_pending", "id", postgresql_where=text("relayed_at IS NULL")),
        Index("ix_outbox_event_set_aside", "id", postgresql_where=text("relay_error IS NOT NULL")),
    )

    organization_id: Mapped[UUID]
    brand_id: Mapped[UUID | None]
    event_type: Mapped[str] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(SmallInteger)
    entity_type: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[UUID]
    actor_type: Mapped[str] = mapped_column(String(20))
    actor_ref: Mapped[str | None] = mapped_column(String(200))
    # Ids and states only: no personal data and no content (events reach other systems).
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Set once by the relay after the event reached the stream and its handlers.
    relayed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the relay set the event aside instead of delivering it (it never could be).
    relay_error: Mapped[str | None] = mapped_column(String(300))
