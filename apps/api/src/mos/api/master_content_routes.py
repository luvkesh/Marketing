"""Master content (backlog 4.1.2). Reading needs ``brand.read``; writing versions needs
``creative.write``; moving a version is checked by the service
(``mos.creative.master.MOVES``): deciding needs ``content.approve``, a person who neither
wrote the version nor sent it to QA, and a passing QA review of that version."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.brief_routes import BriefClaimOut
from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.brand.models import ApprovedClaim
from mos.core.db import OrgContext, tenant_session
from mos.creative import auto_posts, claims, draft_notes, own_work, photo_posts, qa, qa_team
from mos.creative import master as svc
from mos.creative.models import MAX_MASTER_CLAIMS, MasterContent
from mos.website import trend_flow

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["master content"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Status = Literal["draft", "in_qa", "approved", "rejected", "superseded"]


class MasterContentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brief_id: UUID = Field(description="An approved brief.")
    based_on_id: UUID | None = Field(
        default=None, description="The version this one changes; an open draft is superseded."
    )
    concept: str = Field(min_length=1, max_length=2000)
    headline: str = Field(min_length=1, max_length=200)
    core_message: str = Field(min_length=1, max_length=1000)
    body: str = Field(min_length=1, max_length=20000)
    claim_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_MASTER_CLAIMS,
        description="Only the brief's claims.",
    )
    cta: str | None = Field(
        default=None, max_length=200, description="The brief's when left out; blank for none."
    )


class MasterContentMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["draft", "in_qa", "approved", "rejected"]
    note: str | None = Field(
        default=None,
        max_length=2000,
        description="Needed to reject, and to return someone else's version to draft.",
    )
    self_approve: bool = Field(
        default=False,
        description="I wrote this myself and I'm the only approver. Only to approve your own"
        " version when nobody else on the team may approve content (ADR-030); recorded as"
        " self-approved.",
    )


class MasterContentOut(BaseModel):
    id: UUID
    brief_id: UUID
    calendar_entry_id: UUID
    version: int
    status: Status
    concept: str
    headline: str
    core_message: str
    body: str
    claim_ids: list[UUID]
    claims: list[BriefClaimOut]
    cta: str | None
    audience_segment_id: UUID | None
    data_realm: str
    based_on_id: UUID | None
    author_type: Literal["user", "agent"]
    author_user_id: UUID | None
    agent_execution_id: UUID | None
    submitted_at: datetime | None
    submitted_by_id: UUID | None
    decided_at: datetime | None
    decided_by_id: UUID | None
    decision_note: str | None
    superseded_at: datetime | None
    superseded_by_id: UUID | None
    created_at: datetime
    updated_at: datetime
    self_approved: bool = Field(
        default=False,
        description="Approved by the person who wrote it or sent it on, which their role"
        " allowed (ADR-030, ADR-047).",
    )
    you_may_self_approve: bool = Field(
        default=False,
        description="Waiting, yours, and your role lets you approve your own: a Super Admin,"
        " an approver when the business does not ask for a second person, or the only"
        " approver: approve it yourself with self_approve (ADR-030, ADR-047). Checked in"
        " code.",
    )
    checks_passed: bool = Field(
        default=False,
        description="Waiting for a decision and its newest QA checks and AI reviews passed,"
        " and no QA reviewer is still to give a verdict, so a person may approve it now"
        " (mos.creative.qa.approvable). False otherwise.",
    )


def _out(master: MasterContent, claims: dict[UUID, ApprovedClaim]) -> MasterContentOut:
    named = [claims[i] for i in master.claim_ids if i in claims]
    return MasterContentOut(
        **{f: getattr(master, f) for f in MasterContentOut.model_fields if f not in _SHOWN},
        claims=[
            BriefClaimOut(id=c.id, claim_text=c.claim_text, valid_to=c.valid_to) for c in named
        ],
    )


_SHOWN = {"claims", "self_approved", "you_may_self_approve", "checks_passed"}


async def _alone(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> bool:
    return await own_work.may_approve_own(session, ctx, brand_id)


def _own(
    out: MasterContentOut, ctx: OrgContext, alone: bool, passed: bool = False
) -> MasterContentOut:
    """Whether it was self-approved, and whether the caller may self-approve it (ADR-030)."""
    people = (out.author_user_id, out.submitted_by_id)
    return out.model_copy(
        update={
            "self_approved": own_work.self_approved(out.status, out.decided_by_id, people),
            "you_may_self_approve": own_work.may_self_approve(
                ctx, alone=alone, status=out.status, waiting="in_qa", people=people
            ),
            "checks_passed": out.status == "in_qa" and passed,
        }
    )


async def _passed(session: AsyncSession, rows: Sequence[Any]) -> set[UUID]:
    """The waiting versions whose newest QA reviews passed, so a person may decide them."""
    return {
        r.id
        for r in rows
        if r.status == "in_qa" and await qa.approvable(session, "master_content", r.id)
    }


@router.get("/master-content", response_model=list[MasterContentOut])
async def list_master_content(
    s: Read,
    maker: Maker,
    brief_id: UUID | None = None,
    calendar_entry_id: UUID | None = None,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[MasterContentOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.listed(
            session,
            s.brand_id,
            brief_id=brief_id,
            calendar_entry_id=calendar_entry_id,
            status=status,
            limit=limit,
        )
        named = await claims.by_id(session, {i for m in rows for i in m.claim_ids})
        alone = await _alone(session, s.ctx, s.brand_id)
        passed = await _passed(session, rows)
        return [_own(_out(m, named), s.ctx, alone, m.id in passed) for m in rows]


@router.post("/master-content", response_model=MasterContentOut, status_code=201)
async def write_master_content(body: MasterContentIn, s: Write, maker: Maker) -> MasterContentOut:
    """A new draft version for an approved brief; 409 ``content_in_progress`` unless it
    starts from the brief's open draft, which it then supersedes."""
    async with tenant_session(s.ctx, maker) as session:
        master = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            body.brief_id,
            svc.Content(
                concept=body.concept,
                headline=body.headline,
                core_message=body.core_message,
                body=body.body,
                claim_ids=tuple(body.claim_ids),
                cta=body.cta,
            ),
            based_on_id=body.based_on_id,
        )
        await session.refresh(master)
        return _out(master, await claims.by_id(session, set(master.claim_ids)))


@router.get("/master-content/{master_id}", response_model=MasterContentOut)
async def get_master_content(master_id: UUID, s: Read, maker: Maker) -> MasterContentOut:
    async with tenant_session(s.ctx, maker) as session:
        master = await svc.get(session, s.brand_id, master_id)
        alone = await _alone(session, s.ctx, s.brand_id)
        passed = master.id in await _passed(session, [master])
        named = await claims.by_id(session, set(master.claim_ids))
        return _own(_out(master, named), s.ctx, alone, passed)


@router.post("/master-content/{master_id}/status", response_model=MasterContentOut)
async def move_master_content(
    master_id: UUID, body: MasterContentMoveIn, s: Read, maker: Maker, store: Store
) -> MasterContentOut:
    """Send to QA or take back (``creative.write``); approve or reject (``content.approve``,
    a person who neither wrote the version nor sent it to QA; approving needs a passing QA
    review of the version, 409 ``qa_not_passed``, and still-usable claims)."""
    async with tenant_session(s.ctx, maker) as session:
        master = await svc.move(
            session,
            s.ctx,
            s.brand_id,
            master_id,
            target=body.status,
            note=body.note,
            now=datetime.now(UTC),
            self_approve=body.self_approve,
        )
        if master.status == "in_qa":
            # The QA team reviews a person's own version (backlog Q.1.3).
            await qa_team.after_sent_to_qa(session, s.ctx, master)
            # A post written ahead goes on once nothing is left to read it (mos.creative.ahead).
            await auto_posts.after_written(session, s.brand_id, master.calendar_entry_id)
        if master.status in ("approved", "rejected"):
            # Deciding settles the notes still open on it.
            await draft_notes.close(session, s.ctx, master)
        if master.status == "approved":
            # A trend page goes on by itself after each approval (backlog 6.9.3).
            await trend_flow.after_approval(session, store, s.brand_id, master.calendar_entry_id)
            # So does a post from a picture (backlog S.4).
            await photo_posts.after_approval(session, s.brand_id, master.calendar_entry_id)
            # And a post the AI team makes (mos.creative.auto_posts).
            await auto_posts.after_approval(session, s.brand_id, master.calendar_entry_id)
        await session.refresh(master)
        alone = await _alone(session, s.ctx, s.brand_id)
        return _own(_out(master, await claims.by_id(session, set(master.claim_ids))), s.ctx, alone)
