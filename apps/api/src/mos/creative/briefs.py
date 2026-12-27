"""Content briefs (backlog 4.1.1): what one calendar entry's content must do.

A brief version is written from a calendar entry, or from an earlier version of the same
entry's brief. Its objective, KPI, channel and format are the entry's; people write the
topic, audience, key messages, the approved claims the content may use, the inspirations
it must cover (``mos.creative.inspirations``), the call to action, the due date and notes.
Who may do what is decided here, in code (CLAUDE.md constraint 3):

- ``creative.write`` writes drafts, edits them and sends them for review (draft →
  in_review), and may take a version back from review (in_review → draft).
- ``content.approve`` approves (in_review → approved) or rejects with a reason, or sends a
  version back to draft with a note. Only a person decides, and never the person who wrote
  or submitted the version (constraint 12). Sending for review runs the QA checks
  (``mos.creative.qa``); approving needs the version's newest QA review to have passed.
- A brief names only the brand's approved claims that are valid on the entry's planned day
  and have not expired today, in the brand's time zone; claims are checked again when the
  version is sent for review and when it is approved.
- Approving supersedes the entry's earlier approved version. Versions out of draft never
  change their content, and approved, rejected and superseded versions never change at
  all; the database refuses it (migration 0054).
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audience.models import AudienceSegment
from mos.audit import service as audit
from mos.brand.models import ApprovedClaim
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import claims, inspirations, own_work, qa
from mos.creative.models import MAX_BRIEF_CLAIMS, MAX_KEY_MESSAGES, ContentBrief
from mos.planning import api as planning
from mos.planning.calendar import local_of
from mos.planning.models import CalendarEntry

# (from, to) → the permission it needs; "a|b" means either.
MOVES: Final[dict[tuple[str, str], str]] = {
    ("draft", "in_review"): "creative.write",
    ("in_review", "draft"): "creative.write|content.approve",
    ("in_review", "approved"): "content.approve",
    ("in_review", "rejected"): "content.approve",
}
EDITABLE: Final = (
    "topic",
    "audience_segment_id",
    "key_messages",
    "claim_ids",
    "inspiration_ids",
    "cta",
    "due_on",
    "notes",
)
EVENTS: Final = {
    "in_review": "content_brief.submitted",
    "draft": "content_brief.returned",
    "approved": "content_brief.approved",
    "rejected": "content_brief.rejected",
}


async def get(session: AsyncSession, brand_id: UUID, brief_id: UUID) -> ContentBrief:
    brief = await session.get(ContentBrief, brief_id)
    if brief is None or brief.brand_id != brand_id:
        raise not_found("brief")
    return brief


async def _locked(session: AsyncSession, brand_id: UUID, brief_id: UUID) -> ContentBrief:
    brief = await session.get(ContentBrief, brief_id, with_for_update=True)
    if brief is None or brief.brand_id != brand_id:
        raise not_found("brief")
    return brief


def _listed_where(
    brand_id: UUID, calendar_entry_id: UUID | None, status: str | None
) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = [ContentBrief.brand_id == brand_id]
    if calendar_entry_id is not None:
        where.append(ContentBrief.calendar_entry_id == calendar_entry_id)
    if status is not None:
        where.append(ContentBrief.status == status)
    return where


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    calendar_entry_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[ContentBrief]:
    """Newest first, one page at a time."""
    query = select(ContentBrief).where(*_listed_where(brand_id, calendar_entry_id, status))
    rows = await session.scalars(
        query.order_by(ContentBrief.created_at.desc(), ContentBrief.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


async def counted(
    session: AsyncSession,
    brand_id: UUID,
    *,
    calendar_entry_id: UUID | None = None,
    status: str | None = None,
) -> int:
    """How many briefs ``listed`` pages through."""
    query = (
        select(func.count())
        .select_from(ContentBrief)
        .where(*_listed_where(brand_id, calendar_entry_id, status))
    )
    return int(await session.scalar(query) or 0)


async def claims_of(
    session: AsyncSession, briefs: Sequence[ContentBrief]
) -> dict[UUID, ApprovedClaim]:
    return await claims.by_id(session, {i for b in briefs for i in b.claim_ids})


async def _check_claims(
    session: AsyncSession, brief: ContentBrief, entry: CalendarEntry, status: int
) -> None:
    claim_ids = list(brief.claim_ids)
    if len(set(claim_ids)) != len(claim_ids):
        raise ProblemError(422, "duplicate_claim", "each claim may be named once")
    if len(claim_ids) > MAX_BRIEF_CLAIMS:
        raise ProblemError(422, "too_many_claims", f"at most {MAX_BRIEF_CLAIMS} claims")
    bad = await claims.unusable(
        session,
        brief.brand_id,
        claim_ids,
        planned_day=local_of(entry).date(),
        today=await claims.today(session, brief.brand_id),
    )
    if bad:
        raise ProblemError(
            status,
            "claim_not_usable",
            "a brief may name only approved claims valid on the planned day and not expired",
            [u.as_json() for u in bad],
        )


def _messages(values: Sequence[str]) -> list[str]:
    messages = [" ".join(v.split()) for v in values]
    if any(not m for m in messages):
        raise ProblemError(422, "empty_key_message", "a key message cannot be blank")
    if len(messages) > MAX_KEY_MESSAGES:
        raise ProblemError(422, "too_many_key_messages", f"at most {MAX_KEY_MESSAGES}")
    if len({m.lower() for m in messages}) != len(messages):
        raise ProblemError(422, "duplicate_key_message", "each key message may be given once")
    return messages


def _optional(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


async def _check(
    session: AsyncSession,
    brief: ContentBrief,
    entry: CalendarEntry,
    changed: Sequence[str],
) -> None:
    """Checks the fields that changed."""
    if "topic" in changed:
        brief.topic = " ".join(brief.topic.split())
        if not brief.topic:
            raise ProblemError(422, "topic_required", "write the brief's topic")
    if "key_messages" in changed:
        brief.key_messages = _messages(brief.key_messages)
    if "cta" in changed:
        brief.cta = _optional(brief.cta)
    if "notes" in changed:
        brief.notes = _optional(brief.notes)
    if "audience_segment_id" in changed and brief.audience_segment_id is not None:
        segment = await session.get(AudienceSegment, brief.audience_segment_id)
        if segment is None or segment.brand_id != brief.brand_id or segment.status == "archived":
            raise ProblemError(422, "segment_not_found", "unknown audience segment for this brand")
    if "due_on" in changed and brief.due_on is not None:
        planned_day = local_of(entry).date()
        today = datetime.now(UTC).astimezone(ZoneInfo(entry.timezone)).date()
        if brief.due_on < today:
            raise ProblemError(
                422,
                "due_in_past",
                "pick a due day from today on",
                {"today": today.isoformat()},
            )
        if brief.due_on > planned_day:
            raise ProblemError(
                422,
                "due_after_planned",
                "the content must be due on or before its planned day",
                {"planned_day": planned_day.isoformat()},
            )
    if "claim_ids" in changed:
        await _check_claims(session, brief, entry, 422)
    if "inspiration_ids" in changed:
        brief.inspiration_ids = list(brief.inspiration_ids)
        await inspirations.check(session, brief.brand_id, brief.inspiration_ids)


async def _entry(session: AsyncSession, brand_id: UUID, entry_id: UUID) -> CalendarEntry:
    entry = await session.get(CalendarEntry, entry_id, with_for_update=True)
    if entry is None or entry.brand_id != brand_id:
        raise not_found("calendar entry")
    if entry.status == "cancelled":
        raise ProblemError(409, "entry_cancelled", "the calendar entry was cancelled")
    return entry


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    calendar_entry_id: UUID,
    *,
    based_on_id: UUID | None = None,
    values: dict[str, Any],
) -> ContentBrief:
    """A new draft version of the entry's brief. Fields not in ``values`` come from
    ``based_on_id`` (a version of the same entry's brief) or else from the entry."""
    unknown = set(values) - set(EDITABLE)
    if unknown:
        raise ValueError(f"not brief fields: {sorted(unknown)}")
    entry = await _entry(session, brand_id, calendar_entry_id)  # serializes versions
    open_version = await session.scalar(
        select(ContentBrief.id).where(
            ContentBrief.calendar_entry_id == entry.id,
            ContentBrief.status.in_(("draft", "in_review")),
        )
    )
    if open_version is not None:
        raise ProblemError(
            409,
            "brief_in_progress",
            "a version of this entry's brief is already being written or reviewed",
            {"brief_id": str(open_version)},
        )
    if based_on_id is not None:
        base = await get(session, brand_id, based_on_id)
        if base.calendar_entry_id != entry.id:
            raise ProblemError(
                422, "other_entry", "a new version starts from this entry's own brief"
            )
        start: dict[str, Any] = {f: getattr(base, f) for f in EDITABLE}
    else:
        # Due on the planned day, as the form says, unless that day has passed.
        planned_day = local_of(entry).date()
        today = datetime.now(UTC).astimezone(ZoneInfo(entry.timezone)).date()
        start = {
            "topic": entry.topic,
            "audience_segment_id": entry.audience_segment_id,
            "key_messages": [],
            "claim_ids": [],
            "inspiration_ids": [],
            "cta": None,
            "due_on": planned_day if planned_day >= today else None,
            "notes": entry.brief,
        }
    start.update(values)
    latest = await session.scalar(
        select(func.max(ContentBrief.version)).where(ContentBrief.calendar_entry_id == entry.id)
    )
    brief = ContentBrief(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        calendar_entry_id=entry.id,
        version=(latest or 0) + 1,
        status="draft",
        objective_id=entry.objective_id,
        kpi_key=entry.kpi_key,
        channel=entry.channel,
        format=entry.format,
        data_realm=entry.data_realm,
        based_on_id=based_on_id,
        created_by_type="user" if ctx.actor_type == "user" else "agent",
        created_by_id=ctx.actor_id,
        **start,
    )
    # Everything is checked: values copied from an older version may no longer hold.
    await _check(session, brief, entry, EDITABLE)
    session.add(brief)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "content_brief.drafted",
        "content_brief",
        brief.id,
        {
            "brand_id": str(brand_id),
            "calendar_entry_id": str(entry.id),
            "version": brief.version,
            "based_on_id": str(based_on_id) if based_on_id else None,
        },
    )
    await planning.work_moved_on(
        session, ctx, entry.id, "started", reason="Its brief was started in the Studio."
    )
    return brief


async def update(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, brief_id: UUID, values: dict[str, Any]
) -> ContentBrief:
    unknown = set(values) - set(EDITABLE)
    if unknown:
        raise ValueError(f"not brief fields: {sorted(unknown)}")
    brief = await _locked(session, brand_id, brief_id)
    if brief.status != "draft":
        raise ProblemError(
            409, "brief_not_draft", f"a version {brief.status.replace('_', ' ')} cannot be edited"
        )
    entry = await _entry(session, brand_id, brief.calendar_entry_id)
    for field, value in values.items():
        setattr(brief, field, value)
    await _check(session, brief, entry, list(values))
    await session.flush()
    await audit.record(
        session,
        ctx,
        "content_brief.edited",
        "content_brief",
        brief.id,
        {"brand_id": str(brand_id), "version": brief.version, "fields": sorted(values)},
    )
    return brief


def _may(ctx: OrgContext, needed: str) -> bool:
    return any(p in ctx.permissions for p in needed.split("|"))


async def move(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    brief_id: UUID,
    *,
    target: str,
    note: str | None,
    now: datetime,
    self_approve: bool = False,
) -> ContentBrief:
    brief = await _locked(session, brand_id, brief_id)
    current = brief.status
    needed = MOVES.get((current, target))
    if needed is None:
        raise ProblemError(
            409,
            "invalid_transition",
            f"a version {current.replace('_', ' ')} cannot become {target.replace('_', ' ')}",
        )
    if not _may(ctx, needed):
        raise ProblemError(403, "forbidden", f"needs {needed.replace('|', ' or ')}")
    note = _optional(note)
    involved = ctx.actor_id is not None and ctx.actor_id in {
        brief.created_by_id,
        brief.submitted_by_id,
    }
    own = False
    if target in {"approved", "rejected"}:
        if ctx.actor_type != "user":
            raise ProblemError(403, "person_required", "only a person can decide on a brief")
        # The writer does not decide, except a one-person team's self-approval (ADR-030).
        own = await own_work.check(
            session,
            ctx,
            brand_id,
            own=involved,
            target=target,
            self_approve=self_approve,
            refusal="the person who wrote or submitted this version cannot decide on it",
        )
    if target == "rejected" and note is None:
        raise ProblemError(422, "note_required", "say why the brief is rejected")
    if target == "draft" and not involved and note is None:
        raise ProblemError(422, "note_required", "say what to change")

    if target == "in_review":
        if not brief.key_messages:
            raise ProblemError(
                422, "brief_incomplete", "write at least one key message", ["key_messages"]
            )
        entry = await _entry(session, brand_id, brief.calendar_entry_id)
        await _check_claims(session, brief, entry, 422)
        brief.submitted_at, brief.submitted_by_id = now, ctx.actor_id
        brief.decision_note = None
    elif target == "draft":
        brief.decision_note = note
    else:
        if target == "approved":
            if not await qa.passed(session, "content_brief", brief.id):
                raise ProblemError(
                    409, "qa_not_passed", "this version has not passed its QA review"
                )
            entry = await _entry(session, brand_id, brief.calendar_entry_id)
            # Claims can be retired or expire while a brief waits for review.
            await _check_claims(session, brief, entry, 409)
            previous = await session.scalar(
                select(ContentBrief)
                .where(
                    ContentBrief.calendar_entry_id == brief.calendar_entry_id,
                    ContentBrief.status == "approved",
                )
                .with_for_update()
            )
            if previous is not None:
                previous.status = "superseded"
                previous.superseded_at, previous.superseded_by_id = now, brief.id
                await session.flush()
                await audit.record(
                    session,
                    ctx,
                    "content_brief.superseded",
                    "content_brief",
                    previous.id,
                    {"version": previous.version, "by_version": brief.version},
                )
        brief.decided_at, brief.decided_by_id = now, ctx.actor_id
        brief.decision_note = note
    brief.status = target
    await session.flush()
    await audit.record(
        session,
        ctx,
        EVENTS[target],
        "content_brief",
        brief.id,
        {
            "brand_id": str(brand_id),
            "version": brief.version,
            "from": current,
            "note": note,
            **({"self_approved": True} if own else {}),
        },
    )
    if target == "in_review":
        await qa.review(session, ctx, brand_id, "content_brief", brief.id)
    return brief
