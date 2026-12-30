"""Approve one post, several, or a whole month in one click (owner 2026-12-30: "The user can
approve individual posts, multiple together, or even an entire month in one click").

A post the AI team made (``mos.creative.auto_posts``) is ready once its channel post waits for
a yes with everything before it written: usually a post written ahead
(``mos.creative.ahead``), whose brief and main version wait too. ``approve`` approves, for each
post in the order it goes out, its brief, its main version and its channel post (which shows
its pictures), through the same ``move`` as a single approval, so every rule holds: the
approve right, every check and QA reviewer passed, claims still valid, the entry not
cancelled, and who may approve their own work (ADR-047, with the tick). A post that fails
any rule is left out with its reason, as if it had not been touched (its own savepoint), and
the rest go through. Nothing here publishes: Publishing follows the brand's AI level.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.creative import adaptations, auto_posts, briefs, draft_notes, master, own_work
from mos.creative.models import AutoPost
from mos.planning.calendar import local_of

# A month has at most 31 days of posts, a few a day: enough for any one click.
MAX_POSTS: Final = 100
NOT_READY: Final = "not_ready"


@dataclass(frozen=True)
class LeftOut:
    id: UUID
    code: str
    reason: str


@dataclass(frozen=True)
class Outcome:
    approved: list[UUID]
    left_out: list[LeftOut]


def _ready(p: auto_posts.Progress) -> bool:
    return p.stage.stage == "post_review" and not p.checks_failed and p.stage.post is not None


async def month_posts(
    session: AsyncSession, brand_id: UUID, month: date
) -> list[auto_posts.Progress]:
    """The AI team's posts planned in ``month`` (the brand's own calendar days), in the order
    they go out, with where each is."""
    rows = await session.scalars(select(AutoPost).where(AutoPost.brand_id == brand_id))
    found: list[auto_posts.Progress] = []
    for row in rows:
        p = await auto_posts.progress(session, row)
        entry = p.stage.entry
        if entry is None:
            continue
        day = local_of(entry).date()
        if (day.year, day.month) == (month.year, month.month):
            found.append(p)
    return sorted(found, key=lambda p: (local_of(p.stage.entry), p.row.id))  # type: ignore[arg-type]


async def ready_in_month(session: AsyncSession, brand_id: UUID, month: date) -> list[UUID]:
    """The posts "Approve the month" covers: every post of the month ready for its yes."""
    return [p.row.id for p in await month_posts(session, brand_id, month) if _ready(p)]


async def _approve_one(
    session: AsyncSession, ctx: OrgContext, p: auto_posts.Progress, self_approve: bool
) -> None:
    stage, now = p.stage, datetime.now(UTC)
    if stage.brief is not None and stage.brief.status == "in_review":
        await briefs.move(
            session,
            ctx,
            p.row.brand_id,
            stage.brief.id,
            target="approved",
            note=None,
            now=now,
            self_approve=self_approve,
        )
    if stage.master is not None and stage.master.status == "in_qa":
        decided = await master.move(
            session,
            ctx,
            p.row.brand_id,
            stage.master.id,
            target="approved",
            note=None,
            now=now,
            self_approve=self_approve,
        )
        await draft_notes.close(session, ctx, decided)
    assert stage.post is not None  # noqa: S101 (ready)
    post = await adaptations.move(
        session,
        ctx,
        p.row.brand_id,
        stage.post.id,
        target="approved",
        note=None,
        now=now,
        self_approve=self_approve,
    )
    await draft_notes.close(session, ctx, post)


async def approve(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    post_ids: list[UUID],
    *,
    self_approve: bool = False,
) -> Outcome:
    """Approves each post given (see the module docstring) and says which were left out."""
    if ctx.actor_type != "user" or own_work.APPROVE not in ctx.permissions:
        raise ProblemError(403, "forbidden", f"approving needs '{own_work.APPROVE}'")
    wanted = list(dict.fromkeys(post_ids))
    if not 1 <= len(wanted) <= MAX_POSTS:
        raise ProblemError(422, "posts_required", f"approve 1 to {MAX_POSTS} posts at once")
    rows = {
        r.id: r
        for r in await session.scalars(
            select(AutoPost).where(AutoPost.id.in_(wanted), AutoPost.brand_id == brand_id)
        )
    }
    left_out = [
        LeftOut(i, "not_found", "No such post of this brand.") for i in wanted if i not in rows
    ]
    found = [await auto_posts.progress(session, rows[i]) for i in wanted if i in rows]
    found.sort(
        key=lambda p: (
            local_of(p.stage.entry) if p.stage.entry else datetime.max.replace(tzinfo=UTC),
            p.row.id,
        )
    )
    approved: list[UUID] = []
    for p in found:
        if not _ready(p):
            reason = p.waiting or "It is not ready for its yes yet."
            left_out.append(LeftOut(p.row.id, NOT_READY, reason))
            continue
        try:
            async with session.begin_nested():
                await _approve_one(session, ctx, p, self_approve)
        except ProblemError as exc:
            left_out.append(LeftOut(p.row.id, exc.code, exc.title))
            continue
        approved.append(p.row.id)
    await audit.record(
        session,
        ctx,
        "creative.posts_approved",
        "brand",
        brand_id,
        {
            "approved": [str(i) for i in approved],
            "left_out": [{"id": str(x.id), "code": x.code} for x in left_out],
            "self_approve": self_approve,
        },
    )
    return Outcome(approved, left_out)
