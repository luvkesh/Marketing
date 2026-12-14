"""Content briefs (backlog 4.1.1): what one calendar entry's content must do.

A brief version is written from a calendar entry, or from an earlier version of the same
entry's brief. Its objective, KPI, channel and format are the entry's; people write the
topic, audience, key messages, the approved claims the content may use, the call to action,
the due date and notes. Who may do what is decided here, in code (CLAUDE.md constraint 3):

- ``creative.write`` writes drafts, edits them and sends them for review (draft →
  in_review), and may take a version back from review (in_review → draft).
- ``content.approve`` approves (in_review → approved) or rejects with a reason, or sends a
  version back to draft with a note. Only a person decides, and never the person who wrote
  or submitted the version (constraint 12).
- A brief names only the brand's approved claims that are valid on the entry's planned day
  and have not expired today, in the brand's time zone; claims are checked again when the
  version is sent for review and when it is approved.
- Approving supersedes the entry's earlier approved version. Versions out of draft never
  change their content, and approved, rejected and superseded versions never change at
  all; the database refuses it (migration 0054).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audience.models import AudienceSegment
from mos.audit import service as audit
from mos.brand.models import ApprovedClaim
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative.models import MAX_BRIEF_CLAIMS, MAX_KEY_MESSAGES, ContentBrief
from mos.planning.calendar import local_of, zone
from mos.planning.models import CalendarEntry
from mos.tenancy.models import Brand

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


@dataclass(frozen=True)
class Unusable:
    claim_id: UUID
    reason: str  # not_found, not_approved, not_yet_valid, expired

    def as_json(self) -> dict[str, str]:
        return {"claim_id": str(self.claim_id), "reason": self.reason}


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


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    calendar_entry_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[ContentBrief]:
    """Newest first."""
    query = select(ContentBrief).where(ContentBrief.brand_id == brand_id)
    if calendar_entry_id is not None:
        query = query.where(ContentBrief.calendar_entry_id == calendar_entry_id)
    if status is not None:
        query = query.where(ContentBrief.status == status)
    rows = await session.scalars(
        query.order_by(ContentBrief.created_at.desc(), ContentBrief.id.desc()).limit(limit)
    )
    return list(rows)


async def claims_by_id(session: AsyncSession, ids: set[UUID]) -> dict[UUID, ApprovedClaim]:
    if not ids:
        return {}
    rows = await session.scalars(select(ApprovedClaim).where(ApprovedClaim.id.in_(ids)))
    return {c.id: c for c in rows}


async def claims_of(
    session: AsyncSession, briefs: Sequence[ContentBrief]
) -> dict[UUID, ApprovedClaim]:
    return await claims_by_id(session, {i for b in briefs for i in b.claim_ids})


async def today(session: AsyncSession, brand_id: UUID) -> date:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return datetime.now(UTC).astimezone(zone(brand)).date()


async def unusable_claims(
    session: AsyncSession,
    brand_id: UUID,
    claim_ids: Sequence[UUID],
    *,
    planned_day: date,
    today: date,
) -> list[Unusable]:
    """The claims a brief may not name: not the brand's, not approved, not valid yet on the
    planned day, or expired by the later of today and the planned day."""
    if not claim_ids:
        return []
    rows = await session.scalars(
        select(ApprovedClaim).where(
            ApprovedClaim.id.in_(claim_ids), ApprovedClaim.brand_id == brand_id
        )
    )
    found = {c.id: c for c in rows}
    until = max(today, planned_day)
    out: list[Unusable] = []
    for claim_id in claim_ids:
        claim = found.get(claim_id)
        if claim is None:
            out.append(Unusable(claim_id, "not_found"))
        elif claim.status != "approved":
            out.append(Unusable(claim_id, "not_approved"))
        elif claim.valid_from is not None and claim.valid_from > planned_day:
            out.append(Unusable(claim_id, "not_yet_valid"))
        elif claim.valid_to is not None and claim.valid_to < until:
            out.append(Unusable(claim_id, "expired"))
    return out


async def _check_claims(
    session: AsyncSession, brief: ContentBrief, entry: CalendarEntry, status: int
) -> None:
    claim_ids = list(brief.claim_ids)
    if len(set(claim_ids)) != len(claim_ids):
        raise ProblemError(422, "duplicate_claim", "each claim may be named once")
    if len(claim_ids) > MAX_BRIEF_CLAIMS:
        raise ProblemError(422, "too_many_claims", f"at most {MAX_BRIEF_CLAIMS} claims")
    bad = await unusable_claims(
        session,
        brief.brand_id,
        claim_ids,
        planned_day=local_of(entry).date(),
        today=await today(session, brief.brand_id),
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
        if brief.due_on > planned_day:
            raise ProblemError(
                422,
                "due_after_planned",
                "the content must be due on or before its planned day",
                {"planned_day": planned_day.isoformat()},
            )
    if "claim_ids" in changed:
        await _check_claims(session, brief, entry, 422)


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
        start = {
            "topic": entry.topic,
            "audience_segment_id": entry.audience_segment_id,
            "key_messages": [],
            "claim_ids": [],
            "cta": None,
            "due_on": None,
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
    if target in {"approved", "rejected"}:
        if ctx.actor_type != "user":
            raise ProblemError(403, "person_required", "only a person can decide on a brief")
        if involved:
            raise ProblemError(
                403,
                "creator_cannot_approve",
                "the person who wrote or submitted this version cannot decide on it",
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
        {"brand_id": str(brand_id), "version": brief.version, "from": current, "note": note},
    )
    return brief
