"""Channel adaptations (backlog 4.2.2). Reading needs ``brand.read``; writing versions needs
``creative.write`` and stays within the format's limits (422 ``over_format_limit`` naming
every breach; nothing is cut); moving a version is checked by the service
(``mos.creative.adaptations.MOVES``): deciding needs ``content.approve``, a person who
neither wrote the version nor sent it to QA, and a passing QA review of that version."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.core.db import OrgContext, tenant_session
from mos.creative import adaptations as svc
from mos.creative import draft_notes, own_work, qa, qa_team
from mos.creative.models import MAX_ADAPTATION_ASSETS, ChannelAdaptation
from mos.website import trend_flow

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["adaptations"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Status = Literal["draft", "in_qa", "approved", "rejected", "superseded"]
Mode = Literal["reuse", "minor", "convert", "redevelop", "original"]


class AdaptationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    master_content_id: UUID = Field(description="Approved master content.")
    based_on_id: UUID | None = Field(
        default=None, description="The version this one changes; an open draft is superseded."
    )
    channel: str = Field(max_length=20)
    format: str = Field(max_length=30)
    mode: Mode
    copy_: dict[str, str | list[str]] = Field(
        alias="copy",
        default_factory=dict,
        description="Text by field, as GET /format-limits lists them; tags, buttons and "
        "thread posts are lists.",
    )
    asset_version_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_ADAPTATION_ASSETS,
        description="Stored versions of the brand's active assets, in the order shown.",
    )


class AdaptationMoveIn(BaseModel):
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


class AdaptationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: UUID
    master_content_id: UUID
    brief_id: UUID
    calendar_entry_id: UUID
    channel: str
    format: str
    mode: Mode
    version: int
    status: Status
    copy_: dict[str, str | list[str]] = Field(alias="copy", serialization_alias="copy")
    asset_version_ids: list[UUID]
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


def _out(row: ChannelAdaptation) -> AdaptationOut:
    return AdaptationOut.model_validate(row)


_SHOWN = {"claims", "self_approved", "you_may_self_approve", "checks_passed"}


async def _alone(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> bool:
    return await own_work.may_approve_own(session, ctx, brand_id)


def _own(out: AdaptationOut, ctx: OrgContext, alone: bool, passed: bool = False) -> AdaptationOut:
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
        if r.status == "in_qa" and await qa.approvable(session, "channel_adaptation", r.id)
    }


@router.get("/adaptations", response_model=list[AdaptationOut], response_model_by_alias=True)
async def list_adaptations(
    s: Read,
    maker: Maker,
    master_content_id: UUID | None = None,
    brief_id: UUID | None = None,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AdaptationOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.listed(
            session,
            s.brand_id,
            master_content_id=master_content_id,
            brief_id=brief_id,
            status=status,
            limit=limit,
        )
        alone = await _alone(session, s.ctx, s.brand_id)
        passed = await _passed(session, rows)
        return [_own(_out(r), s.ctx, alone, r.id in passed) for r in rows]


@router.post(
    "/adaptations", response_model=AdaptationOut, response_model_by_alias=True, status_code=201
)
async def write_adaptation(body: AdaptationIn, s: Write, maker: Maker) -> AdaptationOut:
    """A new draft version for approved master content in one channel format; 409
    ``adaptation_in_progress`` unless it starts from the open draft for the same brief and
    format, which it then supersedes."""
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            body.master_content_id,
            channel=body.channel,
            format=body.format,
            mode=body.mode,
            copy=body.copy_,
            asset_version_ids=body.asset_version_ids,
            based_on_id=body.based_on_id,
        )
        await session.refresh(row)
        return _out(row)


@router.get(
    "/adaptations/{adaptation_id}", response_model=AdaptationOut, response_model_by_alias=True
)
async def get_adaptation(adaptation_id: UUID, s: Read, maker: Maker) -> AdaptationOut:
    async with tenant_session(s.ctx, maker) as session:
        alone = await _alone(session, s.ctx, s.brand_id)
        row = await svc.get(session, s.brand_id, adaptation_id)
        return _own(_out(row), s.ctx, alone, row.id in await _passed(session, [row]))


@router.post(
    "/adaptations/{adaptation_id}/status",
    response_model=AdaptationOut,
    response_model_by_alias=True,
)
async def move_adaptation(
    adaptation_id: UUID, body: AdaptationMoveIn, s: Read, maker: Maker, store: Store
) -> AdaptationOut:
    """Send to QA or take back (``creative.write``); approve or reject (``content.approve``,
    a person who neither wrote the version nor sent it to QA; approving needs a passing QA
    review of the version, 409 ``qa_not_passed``, and the master content still approved)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.move(
            session,
            s.ctx,
            s.brand_id,
            adaptation_id,
            target=body.status,
            note=body.note,
            now=datetime.now(UTC),
            self_approve=body.self_approve,
        )
        if row.status == "in_qa":
            # The QA team reviews a person's own version (backlog Q.1.3).
            await qa_team.after_sent_to_qa(session, s.ctx, row)
        if row.status in ("approved", "rejected"):
            # Deciding settles the notes still open on it.
            await draft_notes.close(session, s.ctx, row)
        if row.status == "approved":
            # A trend page goes on by itself after each approval (backlog 6.9.3).
            await trend_flow.after_approval(session, store, s.brand_id, row.calendar_entry_id)
        await session.refresh(row)
        alone = await _alone(session, s.ctx, s.brand_id)
        return _own(_out(row), s.ctx, alone)
