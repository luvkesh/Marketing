"""``meta_notice``: one change Meta's webhooks told us about on a connected account.

Meta sends one webhook for every Page and Instagram account that uses the app, to one
address (``mos.api.meta_webhook_routes``). Each change is kept here for the organization
whose account it is: what changed (a comment, a message, a deleted message), Meta's id
for it and whether a read was started. Nothing a customer wrote is kept here: the read
that follows brings the comment or message itself in, from the platform, as every other
read does. The key makes a change Meta sends again (it retries until it hears back, and
may send out of order) a repeat that changes nothing.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

NOTICE_KINDS = ("comment", "message", "message_deleted", "message_edited")
# read: a read of the account was started; kept: Meta told us, but the account has no read
# for it yet (Instagram and Facebook comments and messages come in their own steps).
NOTICE_OUTCOMES = ("read", "kept")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class MetaNotice(IdMixin, TimestampMixin, Base):
    __tablename__ = "meta_notice"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("organization_id", "integration_account_id", "key"),
        CheckConstraint(_in("kind", NOTICE_KINDS), name="kind_valid"),
        CheckConstraint(_in("outcome", NOTICE_OUTCOMES), name="outcome_valid"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    # Meta's field (comments, feed, messages) and what it says changed.
    field: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20))
    # Meta's id of the comment or message, and of the post or conversation it is in.
    ref: Mapped[str] = mapped_column(String(200))
    parent_ref: Mapped[str | None] = mapped_column(String(200))
    # field:kind:ref and the verb: the same change sent again has the same key.
    key: Mapped[str] = mapped_column(String(300))
    # When Meta says the change happened (its own clock, as notices may arrive out of order).
    happened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(10))
    # The resource the read that followed covers, when one was started.
    resource: Mapped[str | None] = mapped_column(String(40))


# Whether an account's comments or private messages could be read, and why not.
READ_RESOURCES = ("post_comments", "messages")
READ_STATUSES = ("reading", "cant_read")


class InboxRead(IdMixin, TimestampMixin, Base):
    """The newest read of one account's comments or private messages: ``reading`` once a
    read succeeded, ``cant_read`` with the platform's reason when it was refused (a
    permission Meta's App Review has not granted yet, for one). Shown on Inbox as "can't
    read, and why". One row per account and resource, replaced by each read."""

    __tablename__ = "inbox_read"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("organization_id", "integration_account_id", "resource"),
        CheckConstraint(_in("resource", READ_RESOURCES), name="resource_valid"),
        CheckConstraint(_in("status", READ_STATUSES), name="status_valid"),
        CheckConstraint("status = 'reading' OR reason IS NOT NULL", name="cant_read_has_reason"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    resource: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(String(500))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
