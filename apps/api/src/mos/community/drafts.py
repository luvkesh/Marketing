"""Reply drafts for found threads (backlog 6.8.3).

A person writes a draft, or edits one; the community writer agent (``d5.community_writer``)
will write them once a live eval activates it (until then it is a draft agent and is not
run). Every save runs the QA checks (``mos.community.reply_qa``) and keeps their result. A
draft is never posted from here: posting is ``community.external_reply`` through the Action
Gateway (6.8.4).
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community import reply_qa
from mos.community.discovery import get as get_thread
from mos.community.models import MAX_DRAFT, CommunityDraft, CommunitySource
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person writes or edits a draft")
    return ctx.user_id


def _text(text: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        raise ProblemError(422, "validation_failed", "the draft is empty")
    if len(cleaned) > MAX_DRAFT:
        raise ProblemError(422, "validation_failed", f"at most {MAX_DRAFT} characters")
    return cleaned


def _audit_data(row: CommunityDraft) -> dict[str, Any]:
    return {
        "thread_id": str(row.thread_id),
        "written_by": row.written_by,
        "qa_passed": row.qa_passed,
        "findings": [f["check"] for f in row.qa.get("findings", [])],
        "chars": len(row.text),
        "claim_ids": [str(c) for c in row.claim_ids],
    }


async def write(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    thread_id: UUID,
    *,
    text: str,
    claim_ids: list[UUID],
) -> CommunityDraft:
    user = _person(ctx)
    thread = await get_thread(session, brand_id, thread_id)
    source = await session.get(CommunitySource, thread.source_id)
    assert source is not None  # noqa: S101 (composite FK)
    cleaned = _text(text)
    ids = list(dict.fromkeys(claim_ids))
    result = await reply_qa.run(
        session, source, thread_id=thread.id, text=cleaned, claim_ids=ids, written_by="person"
    )
    row = CommunityDraft(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        thread_id=thread.id,
        source_id=source.id,
        text=cleaned,
        claim_ids=ids,
        written_by="person",
        created_by=user,
        qa_passed=result.passed,
        qa=result.as_json(),
        qa_at=datetime.now(UTC),
        status="draft",
        data_realm=thread.data_realm,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session, ctx, "community.draft.written", "community_draft", row.id, _audit_data(row)
    )
    return row


async def get(session: AsyncSession, brand_id: UUID, draft_id: UUID) -> CommunityDraft:
    row = await session.get(CommunityDraft, draft_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("draft")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, thread_id: UUID | None = None
) -> list[CommunityDraft]:
    query = select(CommunityDraft).where(CommunityDraft.brand_id == brand_id)
    if thread_id is not None:
        query = query.where(CommunityDraft.thread_id == thread_id)
    query = query.order_by(CommunityDraft.created_at.desc(), CommunityDraft.id).limit(200)
    return list(await session.scalars(query))


async def edit(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    draft_id: UUID,
    *,
    text: str | None = None,
    claim_ids: list[UUID] | None = None,
    status: str | None = None,
) -> CommunityDraft:
    """A person edits a draft (the checks run again) or discards it."""
    user = _person(ctx)
    row = await session.get(CommunityDraft, draft_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("draft")
    if row.status != "draft":
        raise ProblemError(409, "draft_closed", f"the draft is {row.status}")
    if status is not None and status not in ("draft", "discarded"):
        raise ProblemError(422, "validation_failed", f"cannot set status {status!r}")
    if text is not None:
        row.text = _text(text)
    if claim_ids is not None:
        row.claim_ids = list(dict.fromkeys(claim_ids))
    source = await session.get(CommunitySource, row.source_id)
    assert source is not None  # noqa: S101 (composite FK)
    result = await reply_qa.run(
        session,
        source,
        thread_id=row.thread_id,
        text=row.text,
        claim_ids=row.claim_ids,
        written_by=row.written_by,
        draft_id=row.id,
    )
    row.qa_passed = result.passed
    row.qa = result.as_json()
    row.qa_at = datetime.now(UTC)
    row.edited_by = user
    action = "community.draft.edited"
    if status == "discarded":
        row.status = "discarded"
        action = "community.draft.discarded"
    await session.flush()
    await audit.record(session, ctx, action, "community_draft", row.id, _audit_data(row))
    return row
