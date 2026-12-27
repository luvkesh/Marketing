"""What a person has finished in the Academy. Marking or unmarking is audited."""

import re
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.academy.course import can_open, find, lesson_ids
from mos.academy.models import AcademyProgress
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import not_found

VIDEO_ITEM = re.compile(r"^video:[a-z0-9]+(-[a-z0-9]+)*$")


def check_item(
    item: str, explainers: set[str], filmed: frozenset[str] | set[str] | None = None
) -> None:
    """A lesson of the course, or an explainer video in the manifest. With ``filmed`` (the
    lessons whose video is there) the lesson must also have something to open: progress
    counts only lessons that can be taken."""
    if item in lesson_ids():
        found = find(item)
        if filmed is None or (found is not None and can_open(found[1].lesson, filmed)):
            return
        raise not_found("academy lesson or video")
    if VIDEO_ITEM.match(item) and item.removeprefix("video:") in explainers:
        return
    raise not_found("academy lesson or video")


async def finished(session: AsyncSession, ctx: OrgContext) -> dict[str, datetime]:
    rows = await session.execute(
        select(AcademyProgress.item, AcademyProgress.completed_at).where(
            AcademyProgress.organization_id == ctx.org_id,
            AcademyProgress.user_id == ctx.user_id,
        )
    )
    return {item: at for item, at in rows.all()}


async def mark(session: AsyncSession, ctx: OrgContext, item: str) -> datetime:
    now = datetime.now(UTC)
    stmt = (
        insert(AcademyProgress)
        .values(organization_id=ctx.org_id, user_id=ctx.user_id, item=item, completed_at=now)
        .on_conflict_do_nothing(index_elements=["organization_id", "user_id", "item"])
        .returning(AcademyProgress.id)
    )
    new_id = (await session.execute(stmt)).scalar_one_or_none()
    if new_id is not None:
        await audit.record(
            session, ctx, "academy.finished", "academy_progress", new_id, {"item": item}
        )
        return now
    done = await finished(session, ctx)
    return done[item]


async def unmark(session: AsyncSession, ctx: OrgContext, item: str) -> None:
    stmt = (
        delete(AcademyProgress)
        .where(
            AcademyProgress.organization_id == ctx.org_id,
            AcademyProgress.user_id == ctx.user_id,
            AcademyProgress.item == item,
        )
        .returning(AcademyProgress.id)
    )
    gone = (await session.execute(stmt)).scalar_one_or_none()
    if gone is not None:
        await audit.record(
            session, ctx, "academy.unfinished", "academy_progress", gone, {"item": item}
        )
