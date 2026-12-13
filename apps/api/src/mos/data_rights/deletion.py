"""Deleting an organization (backlog 1.7.2; DATABASE_SCHEMA.md §5: deleted organizations'
data is purged 30 days after the request).

An owner schedules the deletion (MFA step-up, checked by the route) by typing the
organization's name. At once the whole organization is paused, so agents and people stop
acting on platforms, and an outbox event lets the purge be scheduled. Until ``purge_after`` an
owner can cancel; the pause then stays until someone releases it, as for any pause (with step-up),
so cancelling never restarts work on its own.
"""

from datetime import datetime, timedelta
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.data_rights.models import OrgDeletion
from mos.governance import service as governance
from mos.iam.models import AppUser
from mos.outbox import service as outbox

GRACE = timedelta(days=30)
OPEN = ("scheduled", "purging")
PAUSE_REASON = "Organization scheduled for deletion"

DeletionStatus = Literal["scheduled", "cancelled", "purging", "purged"]


def status_of(deletion: OrgDeletion) -> DeletionStatus:
    # The table's check constraint allows only these four.
    return cast(DeletionStatus, deletion.status)


async def requester_email(session: AsyncSession, deletion: OrgDeletion) -> str | None:
    email: str | None = await session.scalar(
        select(AppUser.email).where(AppUser.id == deletion.requested_by)
    )
    return email


def _same_name(typed: str, name: str) -> bool:
    """The typed confirmation must be the name itself; spaces around it and letter case are
    forgiven, nothing else."""
    return typed.strip().casefold() == name.strip().casefold()


async def current(session: AsyncSession, ctx: OrgContext) -> OrgDeletion | None:
    """The open request (scheduled, or being purged), if any."""
    found: OrgDeletion | None = await session.scalar(
        select(OrgDeletion).where(
            OrgDeletion.organization_id == ctx.org_id, OrgDeletion.status.in_(OPEN)
        )
    )
    return found


async def schedule(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    organization_name: str,
    confirm_name: str,
    reason: str | None,
    now: datetime,
) -> OrgDeletion:
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people can delete an organization")
    if not _same_name(confirm_name, organization_name):
        raise ProblemError(422, "confirmation_mismatch", "type the organization's name to confirm")
    if await current(session, ctx) is not None:
        raise ProblemError(409, "deletion_scheduled", "a deletion is already scheduled")
    deletion = OrgDeletion(
        organization_id=ctx.org_id,
        requested_by=ctx.user_id,
        status="scheduled",
        reason=reason,
        purge_after=now + GRACE,
    )
    session.add(deletion)
    try:
        await session.flush()
    except IntegrityError:
        raise ProblemError(409, "deletion_scheduled", "a deletion is already scheduled") from None
    switch, _ = await governance.pause(
        session, ctx, scope_type="org", brand_id=None, scope_key=None, reason=PAUSE_REASON
    )
    await audit.record(
        session,
        ctx,
        "org.deletion_scheduled",
        "org_deletion",
        deletion.id,
        {
            "purge_after": deletion.purge_after.isoformat(),
            "reason": reason,
            "pause_id": str(switch.id),
        },
    )
    await outbox.emit(
        session,
        ctx,
        "org.deletion_scheduled",
        "org_deletion",
        deletion.id,
        {"purge_after": deletion.purge_after.isoformat()},
    )
    return deletion


async def cancel(session: AsyncSession, ctx: OrgContext, now: datetime) -> OrgDeletion:
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people can cancel a deletion")
    deletion = await session.scalar(
        select(OrgDeletion)
        .where(OrgDeletion.organization_id == ctx.org_id, OrgDeletion.status.in_(OPEN))
        .with_for_update()
    )
    if deletion is None:
        raise ProblemError(404, "no_deletion", "no deletion is scheduled")
    if deletion.status != "scheduled":
        raise ProblemError(409, "purge_started", "the purge has started and cannot be stopped")
    deletion.status = "cancelled"
    deletion.cancelled_by = ctx.user_id
    deletion.cancelled_at = now
    await session.flush()
    await audit.record(session, ctx, "org.deletion_cancelled", "org_deletion", deletion.id, {})
    await outbox.emit(session, ctx, "org.deletion_cancelled", "org_deletion", deletion.id, {})
    return deletion
