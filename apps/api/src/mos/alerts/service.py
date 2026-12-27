"""Alerts for people (growth backlog G.7.2).

``notify`` writes one alert to each active member who holds a permission (and may see the
brand), leaving out the person who caused it; the same ``source_key`` alerts a person once.
A person reads and marks only their own alerts: every read is filtered by their user id on
top of the organization's row-level security.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.alerts.models import MAX_BODY, MAX_TITLE, Alert
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.iam import service as iam
from mos.iam.models import Membership


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "alerts belong to a person")
    return ctx.user_id


async def recipients(
    session: AsyncSession,
    ctx: OrgContext,
    permission: str,
    brand_id: UUID | None,
    *,
    include_actor: bool = False,
) -> list[UUID]:
    """Active members of the organization whose role holds the permission and who may see
    the brand, without whoever acted (unless ``include_actor``: news about a thing, such as a
    budget passing 80%, not about what that person just did). A member with the
    organization's own role counts when that role holds the permission (its current
    version)."""
    rows = await session.scalars(
        select(Membership).where(
            Membership.organization_id == ctx.org_id, Membership.status == "active"
        )
    )
    out: list[UUID] = []
    for membership in rows.all():
        if membership.user_id == ctx.user_id and not include_actor:
            continue
        brand_ids = membership.brand_ids
        if brand_id is not None and brand_ids is not None and brand_id not in brand_ids:
            continue
        if permission not in await iam.member_permissions(session, membership):
            continue
        out.append(membership.user_id)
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
    include_actor: bool = False,
) -> int:
    users = await recipients(session, ctx, permission, brand_id, include_actor=include_actor)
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


async def clear(session: AsyncSession, ctx: OrgContext, source_key: str) -> int:
    """Mark read everyone's unread alerts for ``source_key``, once what they ask for is no
    longer waiting (an approval decided, expired or voided). Returns how many."""
    result = await session.execute(
        update(Alert)
        .where(
            Alert.organization_id == ctx.org_id,
            Alert.source_key == source_key,
            Alert.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    count = int(result.rowcount or 0)  # type: ignore[attr-defined]
    if count:
        body = {"source_key": source_key, "read": count}
        await audit.record(session, ctx, "alerts.cleared", "organization", ctx.org_id, body)
    return count


def _mine_where(ctx: OrgContext, unread_only: bool) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = [
        Alert.organization_id == ctx.org_id,
        Alert.user_id == _person(ctx),
    ]
    if unread_only:
        where.append(Alert.read_at.is_(None))
    return where


async def mine(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    unread_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[Alert]:
    q = select(Alert).where(*_mine_where(ctx, unread_only))
    return list(
        await session.scalars(
            q.order_by(Alert.created_at.desc(), Alert.id.desc()).limit(limit).offset(offset)
        )
    )


async def mine_count(session: AsyncSession, ctx: OrgContext, *, unread_only: bool = False) -> int:
    """How many alerts ``mine`` pages through."""
    found = await session.scalar(
        select(func.count()).select_from(Alert).where(*_mine_where(ctx, unread_only))
    )
    return int(found or 0)


async def unread_count(session: AsyncSession, ctx: OrgContext) -> int:
    return await mine_count(session, ctx, unread_only=True)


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
