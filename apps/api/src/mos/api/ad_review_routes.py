"""The paid media agent's reviews and the decisions it proposes (backlog 7.4.4): a person
asks it to look at the brand's running campaigns, and approves or rejects each proposed
decision. An approved one is asked of the Action Gateway as that person; the agent never
asks for anything."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from mos.ads import decisions, proposals
from mos.ads.models import MAX_REVIEW_CAMPAIGNS, AdReview
from mos.api.ads_routes import AdDecisionOut, decision_out
from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["ads"])

Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("ads.manage"))]
ReviewStatus = Literal["requested", "analysing", "answered", "failed"]


class AdReviewIn(BaseModel):
    campaign_ids: list[UUID] | None = Field(
        default=None,
        max_length=MAX_REVIEW_CAMPAIGNS,
        description="The running campaigns to look at; by default all of them (at most 10).",
    )


class AdReviewDroppedOut(BaseModel):
    campaign_ref: str
    kind: str
    budget_minor: int | None
    rationale: str
    issues: list[str] = Field(description="Why it was not kept as a proposal.")


class AdReviewOut(BaseModel):
    id: UUID
    brand_id: UUID
    status: ReviewStatus
    requested_by: UUID
    campaigns: int
    confidence: str | None
    gaps: list[str]
    reason: str | None = Field(description="Why it failed.")
    data_realm: str
    created_at: datetime
    finished_at: datetime | None
    proposals: list[AdDecisionOut] = Field(
        description="The decisions it proposed, each waiting for a person (or decided)."
    )
    dropped: list[AdReviewDroppedOut]


class AdProposalApproveIn(BaseModel):
    version: int = Field(ge=1, description="The campaign's version read.")


class AdProposalRejectIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


def _review(row: AdReview, made: list[Any]) -> AdReviewOut:
    return AdReviewOut(
        id=row.id,
        brand_id=row.brand_id,
        status=row.status,
        requested_by=row.requested_by,
        campaigns=row.campaigns,
        confidence=row.confidence,
        gaps=list(row.gaps),
        reason=row.reason,
        data_realm=row.data_realm,
        created_at=row.created_at,
        finished_at=row.finished_at,
        proposals=[decision_out(d) for d in made],
        dropped=[AdReviewDroppedOut(**x) for x in row.dropped],
    )


@router.post("/brands/{brand_id}/ad-reviews", response_model=AdReviewOut, status_code=202)
async def ask_ad_review(body: AdReviewIn, s: Manage, maker: Maker) -> AdReviewOut:
    """Ask the paid media agent to look at the brand's running campaigns; its proposals
    follow (the AdReview workflow). 403 ``people_only``; 409 ``too_many_requests`` (one at a
    time per brand); 422 ``nothing_running``, ``campaign_not_running``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await proposals.ask(session, s.ctx, s.brand_id, body.campaign_ids)
        return _review(row, [])


@router.get("/brands/{brand_id}/ad-reviews", response_model=list[AdReviewOut])
async def list_ad_reviews(s: Read, maker: Maker) -> list[AdReviewOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await proposals.listed(session, s.brand_id)
        return [_review(r, await proposals.proposals_of(session, r.id)) for r in rows]


@router.get("/brands/{brand_id}/ad-reviews/{review_id}", response_model=AdReviewOut)
async def get_ad_review(review_id: UUID, s: Read, maker: Maker) -> AdReviewOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await proposals.get(session, s.brand_id, review_id)
        return _review(row, await proposals.proposals_of(session, row.id))


@router.post("/brands/{brand_id}/ad-decisions/{decision_id}/approve", response_model=AdDecisionOut)
async def approve_ad_decision(
    decision_id: UUID, body: AdProposalApproveIn, s: Manage, maker: Maker
) -> AdDecisionOut:
    """Approve a decision the paid media agent proposed: it is asked of the Action Gateway
    at once as you, like your own decision (``requested``, or ``rejected`` with the
    gateway's reason). 403 ``people_only``; 409 ``not_a_proposal``, ``already_decided``,
    ``version_conflict``, ``proposal_outdated`` (the campaign changed since it was
    proposed), and the refusals of a decision (``learning_period``,
    ``decision_in_flight``, ``budget_reached``, ...)."""
    async with tenant_session(s.ctx, maker) as session:
        d = await decisions.approve(session, s.ctx, s.brand_id, decision_id, body.version)
        return decision_out(d)


@router.post("/brands/{brand_id}/ad-decisions/{decision_id}/reject", response_model=AdDecisionOut)
async def reject_ad_decision(
    decision_id: UUID, body: AdProposalRejectIn, s: Manage, maker: Maker
) -> AdDecisionOut:
    """Reject a decision the paid media agent proposed: nothing is asked. 403
    ``people_only``; 409 ``not_a_proposal``, ``already_decided``."""
    async with tenant_session(s.ctx, maker) as session:
        d = await decisions.reject(session, s.ctx, s.brand_id, decision_id, body.note)
        return decision_out(d)
