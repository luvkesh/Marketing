"""Posts the AI team makes (owner ask, 2026-12-21: "the app flow should be more AI-driven at
every step ... we should see the auto version first, as done by AI, then the manual").

A person asks once for a calendar entry that has no brief yet (``start``), optionally with
inspirations the post must cover and a line on what to say. Code drafts the brief from the
entry (its topic, what the plan says about it), the person's line and the inspirations,
and sends it for review. From there the AI team does every step that needs no decision,
as for a post from a picture (``mos.creative.photo_posts``, whose stages this reuses):

- once a person approves the brief, the copywriter writes the main version and the Brand
  Guardian reviews it (``mos.creative.production``);
- once a person approves it, the social writer writes the post for the entry's channel and
  format (``mos.creative.adaptation_production``). A format that shows pictures or video
  waits until a person picks them (``proceed`` with ``pictures``), since only a person can
  say a picture is right for the post.

So the first thing people read is the AI's finished version; writing it by hand stays
possible on the brief's page. Every decision stays a person's, as for any content, and
never the decision of the person who wrote it (CLAUDE.md constraint 12): ``proceed`` never
approves anything. Nothing here publishes.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import (
    adaptation_production,
    ahead,
    briefs,
    claims,
    formats,
    inspirations,
    photo_posts,
    production,
    qa,
)
from mos.creative.models import AutoPost, ContentBrief, Inspiration
from mos.creative.photo_posts import AUTO_STEPS, NEXT_STEPS, Stage
from mos.iam import service as iam
from mos.planning.calendar import local_of
from mos.planning.models import CalendarEntry

MAX_SAY: Final = 300
MAX_LISTED: Final = 200
_WAITING: Final = {
    "brief_review": "Approve the brief: your AI team then writes the post.",
    "brief_rejected": "The brief was rejected: start a new version of it.",
    "content_writing": "Your AI team is writing the post.",
    "content_draft": "A draft of the main version waits: open it, finish it and send it for "
    "its checks.",
    "content_review": "Approve the main version: your AI team then makes the channel post.",
    "post_writing": "Your AI team is writing the channel post.",
    "post_draft": "A draft of the channel post waits: open it, finish it and send it for "
    "its checks.",
    "post_needs_picture": "Pick the pictures for this post: your AI team then writes it.",
    "post_review": "Approve the post, or ask for changes.",
    "ready": "The post is approved: schedule it in Publishing.",
    "cancelled": "The calendar entry was cancelled.",
}
# A post written ahead, finished while its brief or main version still waits for a yes.
AHEAD_WAITING: Final = (
    "Your AI team wrote this post ahead. Approve its brief, its main version and the post, "
    "in that order."
)
# A post written ahead whose format shows pictures, with none in the library that fit.
NO_PICTURE_FITS: Final = (
    "No picture in your library fits this post and is cleared to use on its day. Pick or "
    "add one, then ask your AI team to go on."
)
# A version waiting for a yes that did not pass its checks cannot be approved (the API
# answers ``qa_not_passed``), so the post says what to do instead of "approve it".
_CHECKS_FAILED: Final = {
    "brief_review": "The checks found something to fix in the brief. Open it to see what.",
    "content_review": "The checks found something to fix in the main version. Open it to see what.",
    "post_review": "The checks found something to fix in the post. Open it to see what.",
}
# The same once the AI writer gave up after its rounds of edits (the request is escalated):
# a person finishes it, and the checks may not have named anything to fix.
_GAVE_UP: Final = {
    "content_review": "Your AI team could not get the main version through its checks, so a "
    "person needs to finish it. Open it to see the checks, then edit it as a new version or "
    "write it yourself from the brief.",
    "post_review": "Your AI team could not get the post through its checks, so a person needs "
    "to finish it. Open it to see the checks, then edit it as a new version.",
}


_TRY_FAILED: Final = {
    "content_to_write": "Your AI team could not finish writing the post last time. Ask it "
    "again, or write it yourself from the brief.",
    "post_to_write": "Your AI team could not finish the channel post last time. Ask it "
    "again, or make the channel version yourself from the main version.",
    "post_needs_picture": "Your AI team could not finish the channel post last time. Pick "
    "the pictures and ask again, or make the channel version yourself from the main version.",
}
# Asked to make a post that shows pictures with none ticked.
NO_PICTURE: Final = "tick at least one picture for this post"


def _stopped(made: object | None) -> bool:
    """Whether the newest request to a writer ended without a version to review."""
    return getattr(made, "status", None) == "failed"


@dataclass(frozen=True)
class StartIn:
    calendar_entry_id: UUID
    inspiration_ids: tuple[UUID, ...] = ()
    # What the person wants said (an offer, an occasion), if anything.
    say: str | None = None
    # Written ahead (``mos.creative.ahead``): each next version is written while the one
    # before waits for its yes, and the AI picks the pictures.
    ahead: bool = False


@dataclass(frozen=True)
class Progress:
    row: AutoPost
    stage: Stage
    next_step: str | None
    waiting: str | None
    inspirations: list[Inspiration] = field(default_factory=list)
    # The entry's format shows pictures or video: the post step needs them chosen.
    needs_picture: bool = False
    # The version waiting for approval did not pass its checks: it is changed, not approved.
    checks_failed: bool = False


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person asks the AI team for a post")
    return ctx.actor_id


def _needs(ctx: OrgContext, permission: str) -> None:
    if permission not in ctx.permissions:
        raise ProblemError(403, "forbidden", f"this step needs '{permission}'")


def _brand_access(ctx: OrgContext, brand_id: UUID) -> None:
    """The AI team works as the person who asked only while they may still work on the
    brand (an owner can narrow a member's brands after they asked)."""
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise ProblemError(
            403,
            "brand_access_lost",
            "The person who asked no longer works on this brand, so the AI team waits"
            " for someone who does to carry on.",
        )


def brief_values(entry: CalendarEntry, say: str | None, chosen: list[UUID]) -> dict[str, object]:
    """The brief code drafts for the entry (see the module docstring)."""
    messages = [say] if say else [entry.topic[:300]]
    notes = entry.brief or None
    return {"key_messages": messages, "notes": notes, "inspiration_ids": chosen}


async def start(session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: StartIn) -> AutoPost:
    who = _person(ctx)
    _needs(ctx, "creative.write")
    say = " ".join(body.say.split()) if body.say else None
    if say is not None and len(say) > MAX_SAY:
        raise ProblemError(422, "say_too_long", f"keep it to {MAX_SAY} characters")
    entry = await session.get(CalendarEntry, body.calendar_entry_id)
    if entry is None or entry.brand_id != brand_id:
        raise not_found("calendar entry")
    if entry.status == "cancelled":
        raise ProblemError(409, "entry_cancelled", "the calendar entry was cancelled")
    started = await session.scalar(
        select(AutoPost.id).where(AutoPost.calendar_entry_id == entry.id)
    )
    if started is not None:
        raise ProblemError(
            409, "already_started", "your AI team is already making this post", {"id": str(started)}
        )
    kept = await session.scalar(
        select(ContentBrief.id).where(
            ContentBrief.calendar_entry_id == entry.id,
            ContentBrief.status.in_(("draft", "in_review", "approved")),
        )
    )
    if kept is not None:
        raise ProblemError(
            409, "brief_exists", "this entry already has a brief", {"brief_id": str(kept)}
        )
    chosen = list(dict.fromkeys(body.inspiration_ids))
    row = AutoPost(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        calendar_entry_id=entry.id,
        started_by=who,
        data_realm=entry.data_realm,
        ahead=body.ahead,
    )
    session.add(row)
    await session.flush()
    brief = await briefs.create(
        session, ctx, brand_id, entry.id, values=brief_values(entry, say, chosen)
    )
    await briefs.move(
        session, ctx, brand_id, brief.id, target="in_review", note=None, now=datetime.now(UTC)
    )
    await audit.record(
        session,
        ctx,
        "creative.auto_post_started",
        "auto_post",
        row.id,
        {
            "brand_id": str(brand_id),
            "calendar_entry_id": str(entry.id),
            "brief_id": str(brief.id),
            "inspirations": len(chosen),
            "ahead": body.ahead,
        },
    )
    if body.ahead:
        await carry_on(session, row)
    return row


async def get(session: AsyncSession, brand_id: UUID, post_id: UUID) -> AutoPost:
    row = await session.get(AutoPost, post_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("auto post")
    return row


async def listed(session: AsyncSession, brand_id: UUID) -> list[AutoPost]:
    rows = await session.scalars(
        select(AutoPost)
        .where(AutoPost.brand_id == brand_id)
        .order_by(AutoPost.created_at.desc(), AutoPost.id)
        .limit(MAX_LISTED)
    )
    return list(rows)


async def progress(session: AsyncSession, row: AutoPost) -> Progress:
    stage = await photo_posts.stage_of(session, row.calendar_entry_id)
    found = await inspirations.by_id(
        session, [] if stage.brief is None else stage.brief.inspiration_ids
    )
    chosen = [] if stage.brief is None else stage.brief.inspiration_ids
    step = NEXT_STEPS.get(stage.stage)
    shape = None if stage.entry is None else formats.limits(stage.entry.channel, stage.entry.format)
    needs_picture = shape is not None and shape.min_media > 0
    waiting = None if step is not None else _WAITING[stage.stage]
    if stage.stage == "post_to_write":
        step = "have the channel post written"
        if needs_picture:
            waiting = NO_PICTURE_FITS if row.ahead else _WAITING["post_needs_picture"]
    # The AI team tried and could not go on (the writer's answer was refused, say): say so,
    # or the post would silently be back where it was.
    if stage.stage == "content_to_write" and _stopped(stage.production):
        waiting = _TRY_FAILED["content_to_write"]
    elif stage.stage == "post_to_write" and _stopped(stage.post_production):
        waiting = _TRY_FAILED["post_needs_picture" if needs_picture else "post_to_write"]
    checks_failed = False
    in_review = {
        "brief_review": ("content_brief", stage.brief),
        "content_review": ("master_content", stage.master),
        "post_review": ("channel_adaptation", stage.post),
    }.get(stage.stage)
    if in_review is not None and in_review[1] is not None:
        checks_failed = not await qa.passed(session, in_review[0], in_review[1].id)
        if checks_failed:
            made = stage.production if stage.stage == "content_review" else stage.post_production
            gave_up = stage.stage != "brief_review" and getattr(made, "status", None) == "escalated"
            waiting = (_GAVE_UP if gave_up else _CHECKS_FAILED)[stage.stage]
        elif stage.stage == "post_review" and any(
            v is not None and v.status != "approved" for v in (stage.brief, stage.master)
        ):
            waiting = AHEAD_WAITING
    return Progress(
        row,
        stage,
        step,
        waiting,
        [found[i] for i in chosen if i in found],
        needs_picture,
        checks_failed,
    )


async def proceed(
    session: AsyncSession,
    ctx: OrgContext,
    row: AutoPost,
    pictures: tuple[UUID, ...] = (),
) -> Progress:
    """Does the next step that needs no decision, as ``ctx`` (see the module docstring).
    The channel post shows ``pictures`` (stored, licensed versions of the brand's media);
    a format that shows media needs them (422 ``picture_needed``)."""
    _person(ctx)
    _needs(ctx, "creative.write")
    _brand_access(ctx, row.brand_id)
    current = await progress(session, row)
    stage = current.stage
    if current.next_step is None:
        raise ProblemError(409, "waiting", current.waiting or "nothing to do now")
    if stage.stage == "brief_draft":
        assert stage.brief is not None  # noqa: S101 (its stage)
        await briefs.move(
            session,
            ctx,
            row.brand_id,
            stage.brief.id,
            target="in_review",
            note=None,
            now=datetime.now(UTC),
        )
    elif stage.stage == "content_to_write":
        assert stage.brief is not None  # noqa: S101 (its stage)
        await production.request(session, ctx, row.brand_id, stage.brief.id)
    elif stage.stage == "post_to_write":
        assert stage.master is not None  # noqa: S101 (its stage)
        assert stage.entry is not None  # noqa: S101 (its stage)
        if current.needs_picture and not pictures:
            raise ProblemError(422, "picture_needed", NO_PICTURE)
        await adaptation_production.request(
            session,
            ctx,
            row.brand_id,
            stage.master.id,
            [
                adaptation_production.TargetIn(
                    stage.entry.channel, stage.entry.format, tuple(dict.fromkeys(pictures))
                )
            ],
        )
    await audit.record(
        session,
        ctx,
        "creative.auto_post_proceeded",
        "auto_post",
        row.id,
        {"brand_id": str(row.brand_id), "stage": stage.stage, "step": current.next_step},
    )
    return await progress(session, row)


async def after_approval(
    session: AsyncSession, brand_id: UUID, calendar_entry_id: UUID
) -> Progress | None:
    """After a person approved this entry's brief or content: when the AI team makes its
    post, the step that follows, as the person who asked. In a savepoint, so the approval
    stands when a step is refused (``creative.auto_post_held``, audited; the post then
    waits for ``proceed``)."""
    row: AutoPost | None = await session.scalar(
        select(AutoPost).where(
            AutoPost.calendar_entry_id == calendar_entry_id, AutoPost.brand_id == brand_id
        )
    )
    if row is None:
        return None
    return await carry_on(session, row)


async def after_written(
    session: AsyncSession, brand_id: UUID, calendar_entry_id: UUID
) -> Progress | None:
    """After the AI team finished a version of this entry's post: when the post is written
    ahead, the steps that follow (``carry_on``). Other posts wait for a person's yes."""
    row: AutoPost | None = await session.scalar(
        select(AutoPost).where(
            AutoPost.calendar_entry_id == calendar_entry_id,
            AutoPost.brand_id == brand_id,
            AutoPost.ahead.is_(True),
        )
    )
    return None if row is None else await carry_on(session, row)


async def carry_on(session: AsyncSession, row: AutoPost) -> Progress:
    """Does every step that needs no decision, as the person who asked: after a person
    approved a version, and for a post written ahead also after a version passed its checks
    (``mos.creative.ahead``; the AI picks its pictures then). In a savepoint, so what came
    before stands when a step is refused (``creative.auto_post_held``, audited; the post then
    waits for ``proceed``)."""
    brand_id = row.brand_id
    try:
        async with session.begin_nested():
            starter = await iam.context_for(session, row.organization_id, row.started_by)
            current = await progress(session, row)
            while current.stage.stage in AUTO_STEPS:
                pictures: tuple[UUID, ...] = ()
                if current.stage.stage == "post_to_write" and current.needs_picture:
                    entry = current.stage.entry
                    if not row.ahead or entry is None:
                        break
                    on = max(local_of(entry).date(), await claims.today(session, brand_id))
                    pictures = await ahead.pick_pictures(session, entry, None, on)
                    if not pictures:
                        break
                current = await proceed(session, starter, row, pictures)
    except ProblemError as exc:
        await audit.record(
            session,
            OrgContext(row.organization_id, "system", None),
            "creative.auto_post_held",
            "auto_post",
            row.id,
            {"brand_id": str(brand_id), "code": exc.code, "reason": exc.title[:300]},
        )
    return await progress(session, row)


async def start_ahead(
    session: AsyncSession, org_id: UUID, started_by: UUID, brand_id: UUID, entry_ids: list[UUID]
) -> int:
    """Starts a post written ahead (``mos.creative.ahead``) for each calendar entry, as the
    person who asked for them (one-click month, part 4: approving a month plan starts its
    posts with no second ask). An entry that already has a brief or a post, or that the
    person may no longer work on, is skipped (each in its own savepoint, audited by
    ``start`` when it starts). Returns how many started."""
    try:
        ctx = await iam.context_for(session, org_id, started_by)
    except ProblemError:
        return 0
    if "creative.write" not in ctx.permissions or (
        ctx.brand_ids is not None and brand_id not in ctx.brand_ids
    ):
        return 0
    started = 0
    for entry_id in dict.fromkeys(entry_ids):
        try:
            async with session.begin_nested():
                await start(session, ctx, brand_id, StartIn(calendar_entry_id=entry_id, ahead=True))
        except ProblemError:
            continue
        started += 1
    return started
