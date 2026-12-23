"""Small helpers for brand-scoped CRUD with audit events. Rules stay in domain services."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import Base, OrgContext
from mos.core.errors import ProblemError, not_found


async def list_rows[M: Base](
    session: AsyncSession, model: type[M], brand_id: UUID, order_by: Any
) -> list[M]:
    stmt = select(model).where(model.brand_id == brand_id).order_by(order_by)  # type: ignore[attr-defined]
    return list((await session.scalars(stmt)).all())


async def get_row[M: Base](
    session: AsyncSession, model: type[M], brand_id: UUID, row_id: UUID
) -> M:
    row = await session.get(model, row_id)
    if row is None or row.brand_id != brand_id:  # type: ignore[attr-defined]
        raise not_found(model.__tablename__)
    return row


async def create_row[M: Base](
    session: AsyncSession, ctx: OrgContext, model: type[M], brand_id: UUID, fields: dict[str, Any]
) -> M:
    row = model(organization_id=ctx.org_id, brand_id=brand_id, **fields)
    session.add(row)
    await _flush(session, model.__tablename__)
    await audit.record(
        session,
        ctx,
        f"{model.__tablename__}.created",
        model.__tablename__,
        row.id,  # type: ignore[attr-defined]
        {"brand_id": str(brand_id)},
    )
    return row


async def update_row[M: Base](
    session: AsyncSession,
    ctx: OrgContext,
    model: type[M],
    brand_id: UUID,
    row_id: UUID,
    fields: dict[str, Any],
    *,
    expected_updated_at: datetime | None = None,
    what: str | None = None,
) -> M:
    """Change a row. With ``expected_updated_at`` (the ``updated_at`` the person's form was
    loaded with) the row is locked and the change refused with 409 ``version_conflict`` when
    someone saved it in between, so a later save never silently undoes an earlier one."""
    row = await get_row(session, model, brand_id, row_id)
    if expected_updated_at is not None:
        await check_unchanged(session, row, expected_updated_at, what or "record")
    for key, value in fields.items():
        setattr(row, key, value)
    await _flush(session, model.__tablename__)
    if hasattr(row, "updated_at"):
        # The database sets it on update: read it back, so the answer carries the new one.
        await session.refresh(row, ["updated_at"])
    await audit.record(
        session,
        ctx,
        f"{model.__tablename__}.updated",
        model.__tablename__,
        row_id,
        {"fields": sorted(fields)},
    )
    return row


async def check_unchanged(
    session: AsyncSession, row: Base, expected_updated_at: datetime, what: str
) -> None:
    """Lock ``row`` and refuse (409 ``version_conflict``) when its ``updated_at`` is no
    longer the one the caller loaded: someone else saved it meanwhile."""
    await session.refresh(row, ["updated_at"], with_for_update=True)
    if row.updated_at != expected_updated_at:  # type: ignore[attr-defined]
        raise ProblemError(
            409,
            "version_conflict",
            f"someone changed this {what} while you were editing; reload to see their changes",
        )


async def delete_row[M: Base](
    session: AsyncSession, ctx: OrgContext, model: type[M], brand_id: UUID, row_id: UUID
) -> None:
    row = await get_row(session, model, brand_id, row_id)
    await session.delete(row)
    await session.flush()
    await audit.record(
        session, ctx, f"{model.__tablename__}.deleted", model.__tablename__, row_id, {}
    )


async def _flush(session: AsyncSession, what: str) -> None:
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ProblemError(409, "conflict", f"{what} conflicts with an existing record") from exc
    except DataError as exc:
        # A value the column cannot hold (too long, too large) is the caller's mistake, not a
        # server error. The schemas bound every field; this is the safety net.
        raise ProblemError(
            422, "validation_failed", f"a value of the {what} is too long or too large"
        ) from exc
