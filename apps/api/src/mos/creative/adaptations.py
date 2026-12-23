"""Channel adaptations (backlog 4.2.2): approved master content adapted to a channel format.

A version holds the copy by field (the fields its format takes, ``mos.creative.formats``),
the stored asset versions it shows, in order, and how it was adapted: ``reuse`` (as is),
``minor`` (small edits), ``convert`` (another form, e.g. a post into a thread),
``redevelop`` (rewritten for the channel) or ``original`` (made for the channel). It names
its author, a person or an agent run (the social writer, 4.2.2 part 2).

- Writing checks the format's limits: copy or media over a limit is refused with every
  breach named, never cut. A measure a limit needs but that is unknown is a breach.
- Moves follow master content: ``creative.write`` sends a draft to QA, which runs the
  deterministic checks; ``content.approve`` approves, rejects with a reason or returns it
  with a note, never the version's author or the person who sent it to QA, and approving
  needs the version's newest QA review passed and the master content still approved.
- Versions never change their content; approving supersedes the earlier approved version
  for the same brief and format (migration 0057).
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import AdaptTarget, TargetField
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative import formats, media, own_work, qa
from mos.creative.models import (
    ADAPTATION_MODES,
    MAX_ADAPTATION_ASSETS,
    ChannelAdaptation,
    MasterContent,
)
from mos.planning import api as planning
from mos.planning.models import CalendarEntry

MOVES: Final[dict[tuple[str, str], str]] = {
    ("draft", "in_qa"): "creative.write",
    ("in_qa", "draft"): "creative.write|content.approve",
    ("in_qa", "approved"): "content.approve",
    ("in_qa", "rejected"): "content.approve",
}
EVENTS: Final = {
    "in_qa": "channel_adaptation.sent_to_qa",
    "draft": "channel_adaptation.returned",
    "approved": "channel_adaptation.approved",
    "rejected": "channel_adaptation.rejected",
}
MAX_TEXT: Final = 20_000
MAX_ITEMS: Final = 50
Copy = Mapping[str, str | Sequence[str]]


async def get(session: AsyncSession, brand_id: UUID, adaptation_id: UUID) -> ChannelAdaptation:
    row = await session.get(ChannelAdaptation, adaptation_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("adaptation")
    return row


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    master_content_id: UUID | None = None,
    brief_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[ChannelAdaptation]:
    """Newest first."""
    query = select(ChannelAdaptation).where(ChannelAdaptation.brand_id == brand_id)
    if master_content_id is not None:
        query = query.where(ChannelAdaptation.master_content_id == master_content_id)
    if brief_id is not None:
        query = query.where(ChannelAdaptation.brief_id == brief_id)
    if status is not None:
        query = query.where(ChannelAdaptation.status == status)
    rows = await session.scalars(
        query.order_by(ChannelAdaptation.created_at.desc(), ChannelAdaptation.id.desc()).limit(
            limit
        )
    )
    return list(rows)


def _limits(channel: str, format: str) -> formats.FormatLimits:
    found = formats.limits(channel, format)
    if found is None:
        raise ProblemError(
            422,
            "unknown_format",
            f"{channel} {format} is not a calendar format",
            [f"{f.channel}/{f.format}" for f in formats.ordered()],
        )
    return found


def target_of(limits: formats.FormatLimits) -> AdaptTarget:
    """The format as the social writer's request states it: each copy field with its limit
    as the platform counts it, the hashtag and mention caps, and the platform's notes."""
    by_field = {t.field: t for t in limits.texts}
    fields = []
    for name in limits.fields():
        limit = by_field.get(name)
        fields.append(
            TargetField(
                name=name,
                many=name in formats.LIST_FIELDS,
                max_length=limit.max_length if limit else None,
                counting=limit.counting if limit else "characters",
                max_items=limit.max_items if limit else None,
                forbidden=limit.forbidden if limit else "",
            )
        )
    return AdaptTarget(
        channel=limits.channel,
        format=limits.format,
        fields=fields,
        max_hashtags=limits.max_hashtags,
        max_mentions=limits.max_mentions,
        notes=[n[:500] for n in limits.notes[:10]],
    )


def clean_copy(limits: formats.FormatLimits, copy: Copy) -> dict[str, str | list[str]]:
    """The copy with blank fields left out; refuses fields the format does not take and
    lists where one text is expected (or the reverse). Text is kept as written."""
    taken = limits.fields()
    out: dict[str, str | list[str]] = {}
    for name, value in copy.items():
        if name not in taken:
            raise ProblemError(
                422,
                "unknown_field",
                f"{limits.channel} {limits.format} takes {', '.join(taken) or 'no copy'}",
                list(taken),
            )
        if name in formats.LIST_FIELDS:
            if isinstance(value, str):
                raise ProblemError(422, "list_expected", f"{name} is a list of texts")
            items = [v for v in value if v.strip()]
            if len(items) > MAX_ITEMS or any(len(v) > MAX_TEXT for v in items):
                raise ProblemError(422, "copy_too_long", f"{name} is too long to keep")
            if items:
                out[name] = items
        else:
            if not isinstance(value, str):
                raise ProblemError(422, "text_expected", f"{name} is one text")
            if len(value) > MAX_TEXT:
                raise ProblemError(422, "copy_too_long", f"{name} is too long to keep")
            if value.strip():
                out[name] = value
    return out


async def asset_media(
    session: AsyncSession, brand_id: UUID, asset_version_ids: Sequence[UUID]
) -> list[formats.Media]:
    """The media of stored versions of the brand's active assets, in the order given."""
    if len(asset_version_ids) > MAX_ADAPTATION_ASSETS:
        raise ProblemError(422, "too_many_assets", f"at most {MAX_ADAPTATION_ASSETS} assets")
    if len(set(asset_version_ids)) != len(asset_version_ids):
        raise ProblemError(422, "duplicate_asset", "each asset version may be shown once")
    found, unusable = await media.load(session, brand_id, asset_version_ids)
    if unusable:
        raise ProblemError(
            422,
            "asset_not_usable",
            "show stored versions of the brand's active assets",
            [str(asset_version_ids[i]) for i in unusable],
        )
    return found


def _author(ctx: OrgContext) -> dict[str, object]:
    if ctx.actor_type == "user" and ctx.actor_id is not None:
        return {"author_type": "user", "author_user_id": ctx.actor_id}
    if ctx.actor_type == "agent" and ctx.actor_id is not None:
        return {"author_type": "agent", "agent_execution_id": ctx.actor_id}
    raise ProblemError(403, "author_required", "an adaptation is written by a person or agent")


def _breaches_problem(found: list[formats.Breach]) -> ProblemError:
    return ProblemError(
        422,
        "over_format_limit",
        "the adaptation breaks the format's limits; change it, nothing is cut",
        [{"field": b.field, "rule": b.rule} for b in found],
    )


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    master_content_id: UUID,
    *,
    channel: str,
    format: str,
    mode: str,
    copy: Copy,
    asset_version_ids: Sequence[UUID] = (),
    based_on_id: UUID | None = None,
) -> ChannelAdaptation:
    """A new draft version for approved master content. Starting from the open draft for
    the same brief and format (``based_on_id``) supersedes it; any other open version
    refuses with 409."""
    master = await session.get(MasterContent, master_content_id)
    if master is None or master.brand_id != brand_id:
        raise not_found("master content")
    if master.status != "approved":
        raise ProblemError(
            409, "master_not_approved", "adaptations are made from approved master content"
        )
    entry = await session.get(CalendarEntry, master.calendar_entry_id)
    if entry is None or entry.status == "cancelled":
        raise ProblemError(409, "entry_cancelled", "the calendar entry was cancelled")
    if mode not in ADAPTATION_MODES:
        raise ProblemError(422, "unknown_mode", "unknown adaptation mode", list(ADAPTATION_MODES))
    limits = _limits(channel, format)
    author = _author(ctx)
    texts = clean_copy(limits, copy)
    shown = await asset_media(session, brand_id, asset_version_ids)
    found = formats.breaches(limits, texts, shown)
    if found:
        raise _breaches_problem(found)
    now = datetime.now(UTC)

    same = (
        ChannelAdaptation.brief_id == master.brief_id,
        ChannelAdaptation.channel == channel,
        ChannelAdaptation.format == format,
    )
    open_version = await session.scalar(
        select(ChannelAdaptation)
        .where(*same, ChannelAdaptation.status.in_(("draft", "in_qa")))
        .with_for_update()
    )
    if based_on_id is not None:
        base = await get(session, brand_id, based_on_id)
        if (base.brief_id, base.channel, base.format) != (master.brief_id, channel, format):
            raise ProblemError(
                422, "other_adaptation", "a new version starts from the same brief and format"
            )
    if open_version is not None and (
        open_version.status != "draft" or open_version.id != based_on_id
    ):
        raise ProblemError(
            409,
            "adaptation_in_progress",
            "start from the version being written, or wait for its QA"
            if open_version.status == "draft"
            else "a version of this adaptation is in QA",
            {"channel_adaptation_id": str(open_version.id), "status": open_version.status},
        )
    latest = await session.scalar(select(func.max(ChannelAdaptation.version)).where(*same))
    row = ChannelAdaptation(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        master_content_id=master.id,
        brief_id=master.brief_id,
        calendar_entry_id=master.calendar_entry_id,
        channel=channel,
        format=format,
        mode=mode,
        version=(latest or 0) + 1,
        status="draft",
        copy=texts,
        asset_version_ids=list(asset_version_ids),
        data_realm=master.data_realm,
        based_on_id=based_on_id,
        **author,
    )
    if open_version is not None:  # the draft this version replaces
        open_version.status = "superseded"
        open_version.superseded_at, open_version.superseded_by_id = now, row.id
        await session.flush()
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "channel_adaptation.drafted",
        "channel_adaptation",
        row.id,
        {
            "brand_id": str(brand_id),
            "master_content_id": str(master.id),
            "channel": channel,
            "format": format,
            "mode": mode,
            "version": row.version,
            "based_on_id": str(based_on_id) if based_on_id else None,
            "agent_execution_id": str(row.agent_execution_id) if row.agent_execution_id else None,
        },
    )
    return row


def _may(ctx: OrgContext, needed: str) -> bool:
    return any(p in ctx.permissions for p in needed.split("|"))


async def move(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    adaptation_id: UUID,
    *,
    target: str,
    note: str | None,
    now: datetime,
    self_approve: bool = False,
) -> ChannelAdaptation:
    row = await session.get(ChannelAdaptation, adaptation_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("adaptation")
    current = row.status
    needed = MOVES.get((current, target))
    if needed is None:
        raise ProblemError(
            409,
            "invalid_transition",
            f"a version {current.replace('_', ' ')} cannot become {target.replace('_', ' ')}",
        )
    if not _may(ctx, needed):
        raise ProblemError(403, "forbidden", f"needs {needed.replace('|', ' or ')}")
    note = (note.strip() or None) if note is not None else None
    involved = ctx.actor_id is not None and ctx.actor_id in {
        row.author_user_id,
        row.submitted_by_id,
    }
    own = False
    if target in {"approved", "rejected"}:
        if ctx.actor_type != "user":
            raise ProblemError(403, "person_required", "only a person can decide on content")
        # The writer does not decide, except a one-person team's self-approval (ADR-030).
        own = await own_work.check(
            session,
            ctx,
            brand_id,
            own=involved,
            target=target,
            self_approve=self_approve,
            refusal="the person who wrote this version or sent it to QA cannot decide on it",
        )
    if target == "rejected" and note is None:
        raise ProblemError(422, "note_required", "say why the adaptation is rejected")
    if target == "draft" and not involved and note is None:
        raise ProblemError(422, "note_required", "say what to change")

    if target == "in_qa":
        row.submitted_at, row.submitted_by_id = now, ctx.actor_id
        row.decision_note = None
    elif target == "draft":
        row.decision_note = note
    else:
        if target == "approved":
            if not await qa.passed(session, "channel_adaptation", row.id):
                raise ProblemError(
                    409, "qa_not_passed", "this version has not passed its QA review"
                )
            master = await session.get(MasterContent, row.master_content_id)
            if master is None or master.status != "approved":
                raise ProblemError(
                    409, "master_not_approved", "the master content is no longer approved"
                )
            entry = await session.get(CalendarEntry, row.calendar_entry_id)
            if entry is None or entry.status == "cancelled":
                raise ProblemError(409, "entry_cancelled", "the calendar entry was cancelled")
            previous = await session.scalar(
                select(ChannelAdaptation)
                .where(
                    ChannelAdaptation.brief_id == row.brief_id,
                    ChannelAdaptation.channel == row.channel,
                    ChannelAdaptation.format == row.format,
                    ChannelAdaptation.status == "approved",
                )
                .with_for_update()
            )
            if previous is not None:
                previous.status = "superseded"
                previous.superseded_at, previous.superseded_by_id = now, row.id
                await session.flush()
                await audit.record(
                    session,
                    ctx,
                    "channel_adaptation.superseded",
                    "channel_adaptation",
                    previous.id,
                    {"version": previous.version, "by_version": row.version},
                )
        row.decided_at, row.decided_by_id = now, ctx.actor_id
        row.decision_note = note
    row.status = target
    await session.flush()
    await audit.record(
        session,
        ctx,
        EVENTS[target],
        "channel_adaptation",
        row.id,
        {
            "brand_id": str(brand_id),
            "channel": row.channel,
            "format": row.format,
            "version": row.version,
            "from": current,
            "note": note,
            **({"self_approved": True} if own else {}),
        },
    )
    if target == "approved":
        await planning.work_moved_on(
            session,
            ctx,
            row.calendar_entry_id,
            "made",
            channel=row.channel,
            reason=f"Its {row.channel} version was approved.",
        )
    if target == "in_qa":
        await qa.review(session, ctx, brand_id, "channel_adaptation", row.id)
    return row
