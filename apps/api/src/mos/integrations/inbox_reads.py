"""Whether an account's comments and private messages can be read (``inbox_read``), for
Inbox's "can't read, and why". Written after each read of those resources by the connector
worker, as the system: ``reading`` after a read that worked, ``cant_read`` with the
platform's reason after one it refused. Only a change of state is audited (reads come
every couple of minutes)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.integrations.meta_webhook_models import READ_RESOURCES, InboxRead
from mos.integrations.models import IntegrationAccount

EVENT = "integration.inbox_read_changed"


def watched(resource: str) -> bool:
    return resource in READ_RESOURCES


async def note(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    resource: str,
    reason: str | None,
    now: datetime | None = None,
) -> InboxRead | None:
    """Records the newest read of ``resource`` (None when it is not one Inbox watches)."""
    if not watched(resource):
        return None
    now = now or datetime.now(UTC)
    status = "reading" if reason is None else "cant_read"
    row = await session.scalar(
        select(InboxRead).where(
            InboxRead.integration_account_id == account.id, InboxRead.resource == resource
        )
    )
    changed = row is None or (row.status, row.reason) != (status, reason)
    if row is None:
        row = InboxRead(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=account.brand_id,
            integration_account_id=account.id,
            resource=resource,
            status=status,
            reason=reason,
            checked_at=now,
        )
        session.add(row)
    else:
        row.status, row.reason, row.checked_at = status, reason, now
    await session.flush()
    if changed:
        await audit.record(
            session,
            ctx,
            EVENT,
            "integration_account",
            account.id,
            {"resource": resource, "status": status, "reason": reason},
        )
    return row


@dataclass(frozen=True)
class ReadState:
    integration_account_id: UUID
    platform: str
    channel: str
    display_name: str
    resource: str
    status: str
    reason: str | None
    checked_at: datetime


async def states(session: AsyncSession, brand_id: UUID) -> list[ReadState]:
    """The brand's connected accounts' newest reads of comments and messages."""
    rows = await session.execute(
        select(InboxRead, IntegrationAccount)
        .join(IntegrationAccount, IntegrationAccount.id == InboxRead.integration_account_id)
        .where(InboxRead.brand_id == brand_id, IntegrationAccount.status != "revoked")
        .order_by(IntegrationAccount.display_name, InboxRead.resource)
    )
    return [
        ReadState(
            account.id,
            account.platform,
            account.channel,
            account.display_name,
            read.resource,
            read.status,
            read.reason,
            read.checked_at,
        )
        for read, account in rows.tuples()
    ]
