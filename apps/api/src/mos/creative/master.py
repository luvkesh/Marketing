"""Master content (backlog 4.1.2): the channel-neutral content for an approved brief.

Each version holds a concept, headline, core message, body, the claims it uses (only the
brief's), a call to action and the brief's audience, and names its author: a person, or an
agent run (the copywriter, 4.1.3). Versions never change their content; a change is a new
version, which supersedes the draft it starts from. Who may do what is decided here:

- ``creative.write`` writes versions and sends a draft to QA (draft → in_qa), which runs
  the deterministic checks (``mos.creative.qa``), and may take it back (in_qa → draft).
- ``content.approve`` approves (in_qa → approved) or rejects with a reason, or returns a
  version to draft with a note. Only a person decides, never the version's author or the
  person who sent it to QA, and only when that version's newest QA review passed.
- Claims are checked again on approval: approved, valid on the planned day, not expired.
- Approving supersedes the brief's earlier approved version. The database keeps every
  version's content fixed (migration 0055).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative import claims, own_work, qa
from mos.creative.models import ContentBrief, MasterContent
from mos.planning import api as planning
from mos.planning.calendar import local_of
from mos.planning.models import CalendarEntry

MOVES: Final[dict[tuple[str, str], str]] = {
    ("draft", "in_qa"): "creative.write",
    ("in_qa", "draft"): "creative.write|content.approve",
    ("in_qa", "approved"): "content.approve",
    ("in_qa", "rejected"): "content.approve",
}
EVENTS: Final = {
    "in_qa": "master_content.sent_to_qa",
    "draft": "master_content.returned",
    "approved": "master_content.approved",
    "rejected": "master_content.rejected",
}


@dataclass(frozen=True)
class Content:
    concept: str
    headline: str
    core_message: str
    body: str
    claim_ids: tuple[UUID, ...] = ()
    cta: str | None = None


async def get(session: AsyncSession, brand_id: UUID, master_id: UUID) -> MasterContent:
    master = await session.get(MasterContent, master_id)
    if master is None or master.brand_id != brand_id:
        raise not_found("master content")
    return master


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    brief_id: UUID | None = None,
    calendar_entry_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[MasterContent]:
    """Newest first."""
    query = select(MasterContent).where(MasterContent.brand_id == brand_id)
    if brief_id is not None:
        query = query.where(MasterContent.brief_id == brief_id)
    if calendar_entry_id is not None:
        query = query.where(MasterContent.calendar_entry_id == calendar_entry_id)
    if status is not None:
        query = query.where(MasterContent.status == status)
    rows = await session.scalars(
        query.order_by(MasterContent.created_at.desc(), MasterContent.id.desc()).limit(limit)
    )
    return list(rows)


def _line(value: str, field: str) -> str:
    clean = " ".join(value.split())
    if not clean:
        raise ProblemError(422, f"{field}_required", f"write the {field.replace('_', ' ')}")
    return clean


def _text(value: str, field: str) -> str:
    clean = value.strip()
    if not clean:
        raise ProblemError(422, f"{field}_required", f"write the {field.replace('_', ' ')}")
    return clean


async def _check_claims(
    session: AsyncSession,
    brief: ContentBrief,
    entry: CalendarEntry,
    claim_ids: tuple[UUID, ...],
    status: int,
) -> None:
    if len(set(claim_ids)) != len(claim_ids):
        raise ProblemError(422, "duplicate_claim", "each claim may be named once")
    outside = [str(c) for c in claim_ids if c not in set(brief.claim_ids)]
    if outside:
        raise ProblemError(
            422, "claim_not_in_brief", "master content uses only the brief's claims", outside
        )
    bad = await claims.unusable(
        session,
        brief.brand_id,
        list(claim_ids),
        planned_day=local_of(entry).date(),
        today=await claims.today(session, brief.brand_id),
    )
    if bad:
        raise ProblemError(
            status,
            "claim_not_usable",
            "a claim is no longer approved or valid on the planned day",
            [u.as_json() for u in bad],
        )


def _author(ctx: OrgContext) -> dict[str, object]:
    if ctx.actor_type == "user" and ctx.actor_id is not None:
        return {"author_type": "user", "author_user_id": ctx.actor_id}
    if ctx.actor_type == "agent" and ctx.actor_id is not None:
        return {"author_type": "agent", "agent_execution_id": ctx.actor_id}
    raise ProblemError(403, "author_required", "master content is written by a person or agent")


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    brief_id: UUID,
    content: Content,
    *,
    based_on_id: UUID | None = None,
) -> MasterContent:
    """A new draft version for an approved brief. Starting from the brief's open draft
    (``based_on_id``) supersedes it; any other open version refuses with 409."""
    brief = await session.get(ContentBrief, brief_id, with_for_update=True)
    if brief is None or brief.brand_id != brand_id:
        raise not_found("brief")
    if brief.status != "approved":
        raise ProblemError(
            409, "brief_not_approved", "master content is written for an approved brief"
        )
    entry = await session.get(CalendarEntry, brief.calendar_entry_id)
    if entry is None or entry.status == "cancelled":
        raise ProblemError(409, "entry_cancelled", "the calendar entry was cancelled")
    author = _author(ctx)
    values = {
        "concept": _text(content.concept, "concept"),
        "headline": _line(content.headline, "headline"),
        "core_message": _text(content.core_message, "core_message"),
        "body": _text(content.body, "body"),
        "cta": (content.cta.strip() or None) if content.cta is not None else brief.cta,
    }
    await _check_claims(session, brief, entry, content.claim_ids, 422)
    now = datetime.now(UTC)

    open_version = await session.scalar(
        select(MasterContent)
        .where(MasterContent.brief_id == brief.id, MasterContent.status.in_(("draft", "in_qa")))
        .with_for_update()
    )
    if based_on_id is not None:
        base = await get(session, brand_id, based_on_id)
        if base.brief_id != brief.id:
            raise ProblemError(
                422, "other_brief", "a new version starts from this brief's own content"
            )
    if open_version is not None and (
        open_version.status != "draft" or open_version.id != based_on_id
    ):
        raise ProblemError(
            409,
            "content_in_progress",
            "start from the version being written, or wait for its QA"
            if open_version.status == "draft"
            else "a version of this content is in QA",
            {"master_content_id": str(open_version.id), "status": open_version.status},
        )
    latest = await session.scalar(
        select(func.max(MasterContent.version)).where(MasterContent.brief_id == brief.id)
    )
    master = MasterContent(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        brief_id=brief.id,
        calendar_entry_id=brief.calendar_entry_id,
        version=(latest or 0) + 1,
        status="draft",
        claim_ids=list(content.claim_ids),
        audience_segment_id=brief.audience_segment_id,
        data_realm=brief.data_realm,
        based_on_id=based_on_id,
        **values,
        **author,
    )
    if open_version is not None:  # the draft this version replaces
        open_version.status = "superseded"
        open_version.superseded_at, open_version.superseded_by_id = now, master.id
        await session.flush()
    session.add(master)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "master_content.drafted",
        "master_content",
        master.id,
        {
            "brand_id": str(brand_id),
            "brief_id": str(brief.id),
            "version": master.version,
            "based_on_id": str(based_on_id) if based_on_id else None,
            "agent_execution_id": str(master.agent_execution_id)
            if master.agent_execution_id
            else None,
        },
    )
    await planning.work_moved_on(
        session, ctx, master.calendar_entry_id, "started", reason="Its post is being written."
    )
    return master


def _may(ctx: OrgContext, needed: str) -> bool:
    return any(p in ctx.permissions for p in needed.split("|"))


async def move(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    master_id: UUID,
    *,
    target: str,
    note: str | None,
    now: datetime,
    self_approve: bool = False,
) -> MasterContent:
    master = await session.get(MasterContent, master_id, with_for_update=True)
    if master is None or master.brand_id != brand_id:
        raise not_found("master content")
    current = master.status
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
        master.author_user_id,
        master.submitted_by_id,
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
        raise ProblemError(422, "note_required", "say why the content is rejected")
    if target == "draft" and not involved and note is None:
        raise ProblemError(422, "note_required", "say what to change")

    if target == "in_qa":
        master.submitted_at, master.submitted_by_id = now, ctx.actor_id
        master.decision_note = None
    elif target == "draft":
        master.decision_note = note
    else:
        if target == "approved":
            if not await qa.passed(session, "master_content", master.id):
                raise ProblemError(
                    409, "qa_not_passed", "this version has not passed its QA review"
                )
            brief = await session.get(ContentBrief, master.brief_id)
            entry = await session.get(CalendarEntry, master.calendar_entry_id)
            if brief is None or entry is None or brief.status != "approved":
                raise ProblemError(409, "brief_not_approved", "the brief is no longer approved")
            if entry.status == "cancelled":
                raise ProblemError(409, "entry_cancelled", "the calendar entry was cancelled")
            await _check_claims(session, brief, entry, tuple(master.claim_ids), 409)
            previous = await session.scalar(
                select(MasterContent)
                .where(
                    MasterContent.brief_id == master.brief_id,
                    MasterContent.status == "approved",
                )
                .with_for_update()
            )
            if previous is not None:
                previous.status = "superseded"
                previous.superseded_at, previous.superseded_by_id = now, master.id
                await session.flush()
                await audit.record(
                    session,
                    ctx,
                    "master_content.superseded",
                    "master_content",
                    previous.id,
                    {"version": previous.version, "by_version": master.version},
                )
        master.decided_at, master.decided_by_id = now, ctx.actor_id
        master.decision_note = note
    master.status = target
    await session.flush()
    await audit.record(
        session,
        ctx,
        EVENTS[target],
        "master_content",
        master.id,
        {
            "brand_id": str(brand_id),
            "version": master.version,
            "from": current,
            "note": note,
            **({"self_approved": True} if own else {}),
        },
    )
    if target == "in_qa":
        await qa.review(session, ctx, brand_id, "master_content", master.id)
    return master
