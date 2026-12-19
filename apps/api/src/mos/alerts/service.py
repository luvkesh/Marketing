"""Alerts for people (growth backlog G.7.2).

``notify`` writes one alert to each active member who holds a permission (and may see the
brand), leaving out the person who caused it; the same ``source_key`` alerts a person once.
A person reads and marks only their own alerts: every read is filtered by their user id on
top of the organization's row-level security.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.alerts.models import MAX_BODY, MAX_TITLE, Alert
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "alerts belong to a person")
    return ctx.user_id


async def recipients(
    session: AsyncSession, ctx: OrgContext, permission: str, brand_id: UUID | None
) -> list[UUID]:
    """Active members of the organization whose role holds the permission and who may see
    the brand, without whoever acted."""
    rows = await session.execute(
        select(Membership.user_id, Membership.role, Membership.brand_ids).where(
            Membership.organization_id == ctx.org_id, Membership.status == "active"
        )
    )
    out: list[UUID] = []
    for user_id, role, brand_ids in rows:
        if user_id == ctx.user_id or permission not in permissions_for(role):
            continue
        if brand_id is not None and brand_ids is not None and brand_id not in brand_ids:
            continue
        out.append(user_id)
    return sorted(out)


async def notify(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    users: Sequence[UUID],
    kind: str,
    title: str,
    body: str,
    link_path: str,
    source_key: str,
    brand_id: UUID | None = None,
) -> int:
    """One alert per person; returns how many were new."""
    if not users:
        return 0
    now = datetime.now(UTC)
    values = [
        {
            "id": uuid7(),
            "organization_id": ctx.org_id,
            "brand_id": brand_id,
            "user_id": u,
            "kind": kind,
            "title": title[:MAX_TITLE],
            "body": body[:MAX_BODY],
            "link_path": link_path,
            "source_key": source_key,
            "created_at": now,
        }
        for u in dict.fromkeys(users)
    ]
    result = await session.execute(
        insert(Alert).values(values).on_conflict_do_nothing().returning(Alert.id)
    )
    made = len(result.all())
    if made:
        body_ = {"kind": kind, "people": made, "source_key": source_key}
        await audit.record(session, ctx, "alerts.sent", "organization", ctx.org_id, body_)
    return made


async def notify_permission(
    session: AsyncSession,
    ctx: OrgContext,
    permission: str,
    *,
    kind: str,
    title: str,
    body: str,
    link_path: str,
    source_key: str,
    brand_id: UUID | None = None,
) -> int:
    users = await recipients(session, ctx, permission, brand_id)
    return await notify(
        session,
        ctx,
        users=users,
        kind=kind,
        title=title,
        body=body,
        link_path=link_path,
        source_key=source_key,
        brand_id=brand_id,
    )


async def mine(
    session: AsyncSession, ctx: OrgContext, *, unread_only: bool = False, limit: int = 50
) -> list[Alert]:
    q = select(Alert).where(Alert.organization_id == ctx.org_id, Alert.user_id == _person(ctx))
    if unread_only:
        q = q.where(Alert.read_at.is_(None))
    return list(
        await session.scalars(q.order_by(Alert.created_at.desc(), Alert.id.desc()).limit(limit))
    )


async def unread_count(session: AsyncSession, ctx: OrgContext) -> int:
    found = await session.scalar(
        select(func.count()).where(
            Alert.organization_id == ctx.org_id,
            Alert.user_id == _person(ctx),
            Alert.read_at.is_(None),
        )
    )
    return int(found or 0)


async def mark_read(session: AsyncSession, ctx: OrgContext, alert_id: UUID) -> Alert:
    row = await session.get(Alert, alert_id)
    # Another person's alert is not found, as another organization's is.
    if row is None or row.user_id != _person(ctx) or row.organization_id != ctx.org_id:
        raise not_found("alert")
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
        await session.flush()
        await audit.record(session, ctx, "alerts.read", "alert", row.id, {})
    return row


async def mark_all_read(session: AsyncSession, ctx: OrgContext) -> int:
    result = await session.execute(
        update(Alert)
        .where(
            Alert.organization_id == ctx.org_id,
            Alert.user_id == _person(ctx),
            Alert.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    count = int(result.rowcount or 0)  # type: ignore[attr-defined]
    if count:
        await audit.record(
            session, ctx, "alerts.read_all", "organization", ctx.org_id, {"read": count}
        )
    return count
