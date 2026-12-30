"""Deleting an organization (backlog 1.7.2; DATABASE_SCHEMA.md §5: deleted organizations'
data is purged 30 days after the request).

An owner schedules the deletion (MFA step-up, checked by the route) by typing the
organization's name. At once the whole organization is paused, so agents and people stop
acting on platforms, and an outbox event lets the purge be scheduled. Until ``purge_after`` an
owner can cancel; the pause then stays until someone releases it, as for any pause (with step-up),
so cancelling never restarts work on its own.

Once ``purge_after`` passes, the worker purges (``purge``): stored files first (those rows
refer to, then whatever is left under the organization's folders), then every
row of every tenant table, children before parents, as the purge's own database role
(``mos_purge``, migration 0032), whose deletes RLS confines to this organization. Kept: the
audit log, the ``org_deletion`` row, and the ``organization`` row as a nameless tombstone
(``deleted``) that both point to, for ten years after the purge (``AUDIT_RETENTION_YEARS``);
then ``expire_retention`` removes them too (migration 0036). People's sign-in identities
(``app_user``) are global and stay; without memberships they no longer reach anything here.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from graphlib import CycleError, TopologicalSorter
from typing import Literal, cast
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.data_rights import exports
from mos.data_rights.models import OrgDeletion
from mos.governance import service as governance
from mos.iam.models import AppUser
from mos.outbox import service as outbox

logger = logging.getLogger("mos.data_rights.deletion")

GRACE = timedelta(days=30)
OPEN = ("scheduled", "purging")
PAUSE_REASON = "Organization scheduled for deletion"

DeletionStatus = Literal["scheduled", "cancelled", "purging", "purged"]


def status_of(deletion: OrgDeletion) -> DeletionStatus:
    # The table's check constraint allows only these four.
    return cast(DeletionStatus, deletion.status)


async def requester(session: AsyncSession, deletion: OrgDeletion) -> tuple[str | None, str | None]:
    """The email and the name (Preferences, "Your name") of the person who asked, if still known."""
    row = (
        await session.execute(
            select(AppUser.email, AppUser.name).where(AppUser.id == deletion.requested_by)
        )
    ).first()
    return (row[0], row[1]) if row else (None, None)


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


# --- the purge (worker only) ---------------------------------------------------------------

# Kept after the purge: the audit log, the deletion request, and the organization row they
# point to (as a tombstone), for AUDIT_RETENTION_YEARS; then ``expire_retention`` removes
# them. The database admits the removal only after the same period (migration 0036), so a
# change needs a migration too.
KEPT_TABLES = frozenset({"organization", "audit_event", "org_deletion"})
AUDIT_RETENTION_YEARS = 10
TOMBSTONE_NAME = "Deleted organization"


class PurgeSetupError(Exception):
    """The purge role cannot delete from a tenant table, or the tables cannot be ordered.
    Nothing is deleted; an operator must fix the grants (``mos.core.rls.grant_purge``)."""


@dataclass(frozen=True)
class Purged:
    # purged, or why nothing was done: scheduled (not due yet) or cancelled.
    status: str
    rows: dict[str, int]
    objects: int
    # Objects under the organization's folders that no row referred to (a settled action's
    # first raw answer, an upload never completed), deleted by the sweep.
    unreferenced: int = 0


def object_prefixes(org_id: UUID) -> tuple[str, ...]:
    """Every folder the organization's objects live in: ``org/<id>/`` (brand files, raw
    platform answers, research copies), ``exports/<id>/`` (data exports) and
    ``erasure-proofs/<id>/`` (erased customers' proof copies)."""
    return (f"org/{org_id}/", f"{exports.PREFIX}/{org_id}/", f"erasure-proofs/{org_id}/")


@dataclass(frozen=True)
class PurgeTable:
    name: str
    # Columns holding object storage keys (``storage_key``, ``*_storage_key``).
    key_columns: tuple[str, ...]


async def purge_plan(session: AsyncSession) -> list[PurgeTable]:
    """Every tenant table except the kept ones, children before parents (foreign keys), read
    from the database catalog so new tables are purged without code changes. Refuses when
    the session's role cannot delete from one of them."""
    found = (
        await session.execute(
            text(
                "SELECT c.relname, has_table_privilege(c.oid, 'DELETE') AS can_delete, "
                "ARRAY(SELECT k.attname::text FROM pg_attribute k WHERE k.attrelid = c.oid "
                "AND k.attnum > 0 AND NOT k.attisdropped "
                "AND (k.attname = 'storage_key' OR k.attname LIKE '%\\_storage\\_key') "
                "ORDER BY k.attnum) AS key_columns "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "JOIN pg_attribute a ON a.attrelid = c.oid "
                "WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p') "
                "AND NOT c.relispartition AND a.attname = 'organization_id' "
                "AND NOT a.attisdropped "
                "ORDER BY c.relname"
            )
        )
    ).all()
    tables = {row.relname: row for row in found if row.relname not in KEPT_TABLES}
    refused = sorted(name for name, row in tables.items() if not row.can_delete)
    if refused:
        raise PurgeSetupError(f"the purge role lacks rights on: {', '.join(refused)}")
    references = (
        await session.execute(
            text(
                "SELECT con.conrelid::regclass::text AS child, "
                "con.confrelid::regclass::text AS parent "
                "FROM pg_constraint con "
                "WHERE con.contype = 'f' AND con.connamespace = current_schema()::regnamespace"
            )
        )
    ).all()
    # A parent waits for its children; rows referring to their own table go in one statement.
    waits: dict[str, set[str]] = {name: set() for name in tables}
    for ref in references:
        if ref.child in tables and ref.parent in tables and ref.child != ref.parent:
            waits[ref.parent].add(ref.child)
    try:
        order = list(TopologicalSorter(waits).static_order())
    except CycleError as err:
        raise PurgeSetupError(f"tables refer to each other in a cycle: {err.args[1]}") from None
    return [PurgeTable(name, tuple(tables[name].key_columns)) for name in order]


async def _claim(
    maker: async_sessionmaker[AsyncSession], ctx: OrgContext, deletion_id: UUID, now: datetime
) -> OrgDeletion:
    """Moves a due deletion to ``purging`` (from then on it cannot be cancelled). Anything
    else is returned as it is: cancelled, purged, or scheduled and not due yet."""
    async with tenant_session(ctx, maker) as session:
        row = await session.get(OrgDeletion, deletion_id, with_for_update=True)
        if row is None or row.organization_id != ctx.org_id:
            raise ValueError(f"no deletion {deletion_id} in organization {ctx.org_id}")
        if row.status == "scheduled" and row.purge_after <= now:
            row.status = "purging"
            await session.flush()
            await audit.record(session, ctx, "org.purge_started", "org_deletion", row.id, {})
        return row


async def purge(
    maker: async_sessionmaker[AsyncSession],
    purge_maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    org_id: UUID,
    deletion_id: UUID,
    now: datetime,
) -> Purged:
    """Purges the organization's data once its deletion is due and not cancelled. Safe to
    run again after a crash: files and rows already gone are simply not found again."""
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    claimed = await _claim(maker, ctx, deletion_id, now)
    if claimed.status != "purging":
        return Purged(claimed.status, {}, 0)

    # Files first: their keys live in the rows.
    async with tenant_session(ctx, purge_maker) as session:
        plan = await purge_plan(session)
        keys: set[str] = set()
        for table in plan:
            if not table.key_columns:
                continue
            rows = sa.table(
                table.name,
                sa.column("organization_id"),
                *(sa.column(c) for c in table.key_columns),
            )
            found = await session.execute(
                select(*(rows.c[c] for c in table.key_columns)).where(
                    rows.c.organization_id == org_id
                )
            )
            keys.update(k for row in found for k in row if k)
    for key in sorted(keys):
        await store.delete(key)
    # Then everything else under the organization's folders: objects no row refers to any
    # more (a settled action's first raw answer, an upload's staging object) go too.
    unreferenced = 0
    for prefix in object_prefixes(org_id):
        unreferenced += await store.delete_prefix(prefix)

    counts: dict[str, int] = {}
    async with tenant_session(ctx, purge_maker) as session:
        for table in plan:
            rows = sa.table(table.name, sa.column("organization_id"))
            result = await session.execute(sa.delete(rows).where(rows.c.organization_id == org_id))
            counts[table.name] = int(result.rowcount)  # type: ignore[attr-defined]

    async with tenant_session(ctx, maker) as session:
        organization = sa.table(
            "organization",
            sa.column("id"),
            sa.column("name"),
            sa.column("legal_name"),
            sa.column("status"),
        )
        await session.execute(
            sa.update(organization)
            .where(organization.c.id == org_id)
            .values(name=TOMBSTONE_NAME, legal_name=None, status="deleted")
        )
        row = await session.get(OrgDeletion, deletion_id, with_for_update=True)
        if row is not None and row.status == "purging":
            row.status = "purged"
            row.purged_at = now
            await session.flush()
        await audit.record(
            session,
            ctx,
            "org.purged",
            "org_deletion",
            deletion_id,
            {
                "rows": {k: v for k, v in counts.items() if v},
                "objects": len(keys),
                "unreferenced_objects": unreferenced,
            },
        )
    return Purged("purged", counts, len(keys), unreferenced)


# --- the end of retention (worker only) -----------------------------------------------------


@dataclass(frozen=True)
class Expired:
    org_id: UUID
    audit_events: int


async def expire_retention(purge_maker: async_sessionmaker[AsyncSession]) -> list[Expired]:
    """Removes what was kept of organizations purged more than ``AUDIT_RETENTION_YEARS`` ago:
    their audit log, deletion requests and tombstone, each organization in its own
    transaction. Nothing of them is left to audit into, so the operational log records each
    organization id and how many audit events went. Runs as the purge role, which can only
    call the two database functions that check the age (migration 0036)."""
    async with purge_maker() as session, session.begin():
        due = list(await session.scalars(text("SELECT mos_retention_expired_orgs()")))
    expired: list[Expired] = []
    for org_id in due:
        ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
        async with tenant_session(ctx, purge_maker) as session:
            removed = await session.scalar(text("SELECT mos_end_retention()"))
        if removed is None:  # another run got there first
            continue
        logger.info(
            "retention ended: the kept records of a deleted organization were removed",
            extra={"organization_id": str(org_id), "audit_events": removed},
        )
        expired.append(Expired(org_id, int(removed)))
    return expired
