"""The brand's WhatsApp message templates (backlog 6.6.1)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# Ours, on the way to Meta: queued (a person asked; the workflow submits it), waiting for an
# approval the gateway wants, or sent with the answer lost (unknown: read before sending
# again). Then Meta's review as the product keeps it (mos.connectors.whatsapp_cloud):
# pending, approved, rejected, paused, disabled, deleted. failed: refused before Meta took it.
IN_FLIGHT = ("queued", "awaiting_approval", "unknown")
REVIEWED = ("pending", "approved", "rejected", "paused", "disabled", "deleted")
TEMPLATE_STATUSES = (*IN_FLIGHT, *REVIEWED, "failed")
CATEGORIES = ("MARKETING", "UTILITY", "AUTHENTICATION")
MAX_SUBMIT_ATTEMPTS = 5


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class WhatsAppTemplate(IdMixin, TimestampMixin, Base):
    """One message template of a WhatsApp Business account: one name in one language. Made
    in the product from approved creative and submitted for Meta's review, or made in
    WhatsApp Manager and mirrored. Its status comes from the account's sync; only an
    approved template is ever sent."""

    __tablename__ = "whatsapp_template"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        # Meta: a name is unique per language in an account. One that failed before Meta
        # took it frees its name for another try.
        Index(
            "uq_whatsapp_template_name",
            "integration_account_id",
            "name",
            "language",
            unique=True,
            postgresql_where="status <> 'failed'",
        ),
        UniqueConstraint("integration_account_id", "platform_ref"),
        CheckConstraint(_in("status", TEMPLATE_STATUSES), name="status_valid"),
        CheckConstraint(_in("category", CATEGORIES), name="category_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("name ~ '^[a-z0-9_]+$'", name="name_valid"),
        CheckConstraint("jsonb_typeof(components) = 'array'", name="components_list"),
        CheckConstraint(f"attempts BETWEEN 0 AND {MAX_SUBMIT_ATTEMPTS}", name="attempts_range"),
        # Ours names who asked; a mirrored one names nobody and was never on its way.
        CheckConstraint(
            f"NOT {_in('status', IN_FLIGHT)} OR requested_by IS NOT NULL", name="sent_by_a_person"
        ),
        CheckConstraint(
            "(adaptation_id IS NULL) = (requested_by IS NULL)", name="ours_or_mirrored"
        ),
        CheckConstraint(
            f"NOT {_in('status', REVIEWED)} OR platform_ref IS NOT NULL", name="reviewed_has_ref"
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL", name="says_why"
        ),
        Index("ix_whatsapp_template_account", "integration_account_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    # The approved whatsapp/broadcast adaptation it was made from (ours only).
    adaptation_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(512))
    language: Mapped[str] = mapped_column(String(15))
    category: Mapped[str] = mapped_column(String(20))
    # Header, body, footer and buttons as Meta takes and returns them.
    components: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20))
    # Meta's own word for its status, and its id of the template.
    platform_status: Mapped[str | None] = mapped_column(String(30))
    platform_ref: Mapped[str | None] = mapped_column(String(64))
    # Why it failed or what is not known yet; Meta's rejection or pause reason.
    reason: Mapped[str | None] = mapped_column(String(1000))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    action_request_id: Mapped[UUID | None]
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # The newest sync that read it.
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
