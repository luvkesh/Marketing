"""Learning records (backlog 8.5.1, ``mos.learnings.service``): a finding proposed in code
from an accepted experiment analysis or a decision's observed outcome, reviewed by a person
who is not its creator, and promoted into the brand's confirmed facts. Proposing needs
``planning.write``; accepting or rejecting ``approvals.decide``; promoting ``facts.confirm``
(it writes a confirmed fact); reading ``brand.read``."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.learnings import service
from mos.learnings.models import LearningRecord

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["learnings"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Review = Annotated[BrandScope, Depends(brand_scope("approvals.decide"))]
Promote = Annotated[BrandScope, Depends(brand_scope("facts.confirm"))]
Status = Literal["proposed", "accepted", "rejected", "promoted"]


class LearningIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: service.SourceType = Field(
        description="experiment_analysis (accepted), ad_decision or optimization_decision"
        " (evaluated, with a known outcome)."
    )
    source_id: UUID


class ScopeOut(BaseModel):
    channel: str | None = Field(description="None: not one channel.")
    format: str | None = Field(description="None: not one format.")
    audience: dict[str, Any] | None


class LearningOut(BaseModel):
    id: UUID
    source_kind: Literal["experiment", "decision_outcome"]
    experiment_analysis_id: UUID | None
    ad_decision_id: UUID | None
    optimization_decision_id: UUID | None
    statement: str = Field(description="Written in code from the source's stored numbers.")
    figures: dict[str, Any] = Field(
        description="The numbers the statement quotes, as decimal strings from the source rows."
    )
    evidence_refs: list[str]
    classification: Literal["causal", "observational"] = Field(
        description="causal only from an accepted randomized test; otherwise seen together,"
        " not proven to cause."
    )
    classification_reason: str
    meaning: str = Field(description="The classification in plain words.")
    scope: ScopeOut
    kpi_key: str
    status: Status
    created_by_type: Literal["user", "agent", "system"]
    created_by: UUID | None
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    review_note: str | None
    promoted_by: UUID | None
    promoted_at: datetime | None
    fact_key: str | None = Field(description="The confirmed fact it was promoted to.")
    created_at: datetime
    data_realm: str


class LearningReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=2000)


def learning_out(row: LearningRecord) -> LearningOut:
    return LearningOut(
        id=row.id,
        source_kind=row.source_kind,
        experiment_analysis_id=row.experiment_analysis_id,
        ad_decision_id=row.ad_decision_id,
        optimization_decision_id=row.optimization_decision_id,
        statement=row.statement,
        figures=row.figures,
        evidence_refs=list(row.evidence_refs),
        classification=row.classification,
        classification_reason=row.classification_reason,
        meaning=service.fact_value(row)["meaning"],
        scope=ScopeOut(channel=row.channel, format=row.format, audience=row.audience),
        kpi_key=row.kpi_key,
        status=row.status,
        created_by_type=row.created_by_type,
        created_by=row.created_by,
        reviewed_by=row.reviewed_by,
        reviewed_at=row.reviewed_at,
        review_note=row.review_note,
        promoted_by=row.promoted_by,
        promoted_at=row.promoted_at,
        fact_key=row.fact_key,
        created_at=row.created_at,
        data_realm=row.data_realm,
    )


@router.post("/learnings", response_model=LearningOut, status_code=201)
async def propose_learning(body: LearningIn, s: Write, maker: Maker) -> LearningOut:
    """Propose the finding of one source; its statement is written in code. 409
    ``not_accepted``, ``nothing_learned`` (inconclusive or stopped early), ``not_observed``,
    ``outcome_unavailable`` or ``already_proposed``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.propose(session, s.ctx, s.brand_id, body.source, body.source_id)
        return learning_out(row)


@router.get("/learnings", response_model=list[LearningOut])
async def list_learnings(
    s: Read,
    maker: Maker,
    status: Annotated[Status | None, Query(description="Only this status.")] = None,
) -> list[LearningOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        return [learning_out(r) for r in await service.listed(session, s.brand_id, status)]


@router.get("/learnings/{learning_id}", response_model=LearningOut)
async def get_learning(learning_id: UUID, s: Read, maker: Maker) -> LearningOut:
    async with tenant_session(s.ctx, maker) as session:
        return learning_out(await service.get(session, s.brand_id, learning_id))


@router.post("/learnings/{learning_id}/accept", response_model=LearningOut)
async def accept_learning(
    learning_id: UUID, body: LearningReviewIn, s: Review, maker: Maker
) -> LearningOut:
    """403 ``creator_cannot_review`` for its creator; 409 ``not_proposed``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.review(session, s.ctx, s.brand_id, learning_id, "accept", body.note)
        return learning_out(row)


@router.post("/learnings/{learning_id}/reject", response_model=LearningOut)
async def reject_learning(
    learning_id: UUID, body: LearningReviewIn, s: Review, maker: Maker
) -> LearningOut:
    """A rejection needs a note (422). 403 ``creator_cannot_review``; 409 ``not_proposed``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.review(session, s.ctx, s.brand_id, learning_id, "reject", body.note)
        return learning_out(row)


@router.post("/learnings/{learning_id}/promote", response_model=LearningOut)
async def promote_learning(learning_id: UUID, s: Promote, maker: Maker) -> LearningOut:
    """Write an accepted learning into the brand's confirmed facts (key ``learning.<id>``).
    409 ``not_accepted``, ``already_promoted``, ``not_causal`` or ``realm_mismatch``."""
    async with tenant_session(s.ctx, maker) as session:
        return learning_out(await service.promote(session, s.ctx, s.brand_id, learning_id))
