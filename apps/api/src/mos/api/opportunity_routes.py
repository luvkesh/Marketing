"""Content opportunities, ranked by a score computed in code (backlog 3.3.1; PRD RES-02),
and suggestions from the opportunity analyst (3.3.3) that people accept or reject.
Reading needs ``knowledge.read``; recording, editing, deciding, weighting and asking for
suggestions need ``planning.write``. Every score carries its breakdown, methodology and the
weight versions it used, and is labelled as prioritization, not prediction."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.opportunities import query_pages as from_query_pages
from mos.opportunities import refreshes as from_refreshes
from mos.opportunities import scoring, suggestions
from mos.opportunities import service as svc
from mos.opportunities import trends as from_trends
from mos.opportunities.models import (
    MAX_SUGGESTION_FINDINGS,
    OPEN_STATUSES,
    ContentOpportunity,
    OpportunitySuggestion,
)
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["opportunities"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Rating = Annotated[int, Field(ge=1, le=5)]
Status = Literal["new", "accepted", "rejected", "planned"]
Kind = Literal["topic", "trend", "refresh", "overlap", "gap"]
FactorKey = Literal[
    "objective_alignment", "audience_fit", "evidence_strength", "demand_signal", "effort", "risk"
]


class OpportunityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    risks: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        default_factory=list, max_length=10
    )
    objective_ids: list[UUID] = Field(default_factory=list, max_length=svc.MAX_OBJECTIVES)
    audience_segment_ids: list[UUID] = Field(default_factory=list, max_length=svc.MAX_SEGMENTS)
    finding_ids: list[UUID] = Field(default_factory=list, max_length=svc.MAX_FINDINGS)
    audience_fit: Rating | None = Field(
        default=None, description="1 (poor) to 5 (strong); needs a linked audience segment."
    )
    effort: Rating | None = Field(default=None, description="1 (little) to 5 (a lot).")
    risk_level: Rating | None = Field(default=None, description="1 (low) to 5 (high).")


class OpportunityPatch(BaseModel):
    """Only the fields given change; a list replaces the current links. ``null`` clears a
    rating (the factor becomes unavailable)."""

    model_config = ConfigDict(extra="forbid")
    topic: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    risks: list[Annotated[str, Field(min_length=1, max_length=300)]] | None = Field(
        default=None, max_length=10
    )
    objective_ids: list[UUID] | None = Field(default=None, max_length=svc.MAX_OBJECTIVES)
    audience_segment_ids: list[UUID] | None = Field(default=None, max_length=svc.MAX_SEGMENTS)
    finding_ids: list[UUID] | None = Field(default=None, max_length=svc.MAX_FINDINGS)
    audience_fit: Rating | None = None
    effort: Rating | None = None
    risk_level: Rating | None = None


class OpportunityStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Status
    reason: str | None = Field(
        default=None, min_length=3, max_length=500, description="Required to reject."
    )


class FactorOut(BaseModel):
    factor: FactorKey
    label: str
    status: Literal["ok", "unavailable"]
    value: Decimal | None = Field(description="0 to 1.")
    weight: Decimal = Field(description="The factor's normalized weight (weights sum to 1).")
    contribution: Decimal | None = Field(description="Points of the score from this factor.")
    reason: str | None = Field(description="Why the factor is unavailable.")
    basis: dict[str, Any]


class OpportunityScoreOut(BaseModel):
    label: str = Field(description='Always "Prioritization, not prediction".')
    methodology: str
    classification: Literal["calculated"] = "calculated"
    status: Literal["ok", "unavailable"]
    value: Decimal | None = Field(description="Points from 0 to 100.")
    reason: str | None = Field(description="Why there is no score (low_coverage).")
    coverage: Decimal = Field(description="Share of the weight whose factors are available.")
    weights_version: int | None = Field(
        description="0: the methodology's default factor weights; null in a preview."
    )
    objective_weights_version: int | None
    scored_at: datetime | None
    stale: bool = Field(
        description="An open opportunity that would score differently now (objective "
        "weights or findings changed): rescore to update it."
    )
    factors: list[FactorOut]


class OpportunityOut(BaseModel):
    id: UUID
    kind: Kind
    trend_signal_id: UUID | None = Field(description="The trend it was made from (kind trend).")
    page_refresh_signal_id: UUID | None = Field(
        description="The page refresh proposal it was made from (kind refresh)."
    )
    query_page_signal_id: UUID | None = Field(
        description="The search query it was made from (kind overlap or gap)."
    )
    topic: str
    description: str | None
    risks: list[str]
    status: Status
    status_reason: str | None
    data_realm: str
    created_by_type: str
    proposed_by_execution_id: UUID | None = Field(
        description="The opportunity analyst's run, when a person accepted its candidate."
    )
    created_at: datetime
    updated_at: datetime
    objective_ids: list[UUID]
    audience_segment_ids: list[UUID]
    finding_ids: list[UUID]
    active_finding_grades: list[str]
    audience_fit: int | None
    effort: int | None
    risk_level: int | None
    score: OpportunityScoreOut


class FactorWeightOut(BaseModel):
    factor: FactorKey
    label: str
    definition: str
    raw_weight: int
    normalized_weight: Decimal
    display_percent: Decimal


class OpportunityWeightsOut(BaseModel):
    version: int = Field(description="0: the methodology's defaults (the brand set none).")
    methodology: str
    label: str
    min_coverage: Decimal
    factors: list[FactorWeightOut]


class OpportunityWeightsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    raw: dict[FactorKey, Annotated[int, Field(ge=0, le=100)]] = Field(
        description="Raw importance per factor, 0 to 100; stored normalized to sum to 1."
    )


class OpportunityWeightsSaved(OpportunityWeightsOut):
    rescored: int = Field(description="Open opportunities whose score changed.")


class OpportunityPreviewItem(BaseModel):
    id: UUID
    topic: str
    status: Status
    current: Decimal | None = Field(description="The stored score.")
    preview: OpportunityScoreOut


class OpportunityPreviewOut(BaseModel):
    weights: dict[FactorKey, Decimal]
    opportunities: list[OpportunityPreviewItem]


class RescoreOut(BaseModel):
    rescored: int


LABELS = {f.key: f.label for f in scoring.FACTORS}


def _factors(breakdown: list[dict[str, Any]]) -> list[FactorOut]:
    return [
        FactorOut(
            factor=b["factor"],
            label=LABELS[b["factor"]],
            status=b["status"],
            value=None if b["value"] is None else Decimal(b["value"]),
            weight=Decimal(b["weight"]),
            contribution=None if b["contribution"] is None else Decimal(b["contribution"]),
            reason=b["reason"],
            basis=b["basis"],
        )
        for b in breakdown
    ]


def _stored_score(o: ContentOpportunity, stale: bool) -> OpportunityScoreOut:
    return OpportunityScoreOut(
        label=scoring.LABEL,
        methodology=o.scoring_model_version,
        status="ok" if o.score_status == "ok" else "unavailable",
        value=o.score,
        reason=o.score_reason,
        coverage=o.coverage,
        weights_version=o.weights_version,
        objective_weights_version=o.objective_weights_version,
        scored_at=o.scored_at,
        stale=stale,
        factors=_factors(o.score_breakdown),
    )


def _out(d: svc.Detail) -> OpportunityOut:
    o = d.opportunity
    return OpportunityOut(
        id=o.id,
        kind=cast(Kind, o.kind),
        trend_signal_id=o.trend_signal_id,
        page_refresh_signal_id=o.page_refresh_signal_id,
        query_page_signal_id=o.query_page_signal_id,
        topic=o.topic,
        description=o.description,
        risks=o.risks,
        status=cast(Status, o.status),
        status_reason=o.status_reason,
        data_realm=o.data_realm,
        created_by_type=o.created_by_type,
        proposed_by_execution_id=o.proposed_by_execution_id,
        created_at=o.created_at,
        updated_at=o.updated_at,
        objective_ids=d.links.objective_ids,
        audience_segment_ids=d.links.segment_ids,
        finding_ids=d.links.finding_ids,
        active_finding_grades=d.grades,
        audience_fit=o.audience_fit,
        effort=o.effort,
        risk_level=o.risk_level,
        score=_stored_score(o, d.stale),
    )


def _weights_out(w: svc.FactorWeights) -> OpportunityWeightsOut:
    shown = w.display()
    return OpportunityWeightsOut(
        version=w.version,
        methodology=scoring.METHODOLOGY,
        label=scoring.LABEL,
        min_coverage=scoring.MIN_COVERAGE,
        factors=[
            FactorWeightOut(
                factor=cast(FactorKey, f.key),
                label=f.label,
                definition=f.definition,
                raw_weight=w.raw[f.key],
                normalized_weight=w.normalized[f.key],
                display_percent=shown[f.key],
            )
            for f in scoring.FACTORS
        ],
    )


async def _one(session: Any, s: BrandScope, opportunity: ContentOpportunity) -> OpportunityOut:
    await session.refresh(opportunity)
    (detail,) = await svc.details(session, [opportunity], await svc.context(session, s.brand_id))
    return _out(detail)


OpportunityListStatus = Literal["open", "new", "accepted", "rejected", "planned", "all"]
OpportunityRealm = Literal["live", "demo", "test"]


def _opportunities_where(
    brand_id: UUID, status: OpportunityListStatus, realm: OpportunityRealm | None
) -> list[Any]:
    where: list[Any] = [ContentOpportunity.brand_id == brand_id]
    if status == "open":
        where.append(ContentOpportunity.status.in_(OPEN_STATUSES))
    elif status != "all":
        where.append(ContentOpportunity.status == status)
    if realm is not None:
        where.append(ContentOpportunity.data_realm == realm)
    return where


@router.get("/opportunities", response_model=list[OpportunityOut])
async def list_opportunities(
    s: Read,
    maker: Maker,
    status: OpportunityListStatus = "open",
    realm: OpportunityRealm | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[OpportunityOut]:
    """Ranked: scored first by score, then coverage, then oldest; unscored last. One page at a
    time; ``/opportunities/count`` says how many there are."""
    query = (
        select(ContentOpportunity)
        .where(*_opportunities_where(s.brand_id, status, realm))
        .order_by(
            ContentOpportunity.score.desc().nulls_last(),
            ContentOpportunity.coverage.desc(),
            ContentOpportunity.created_at,
            ContentOpportunity.id,
        )
        .limit(limit)
        .offset(offset)
    )
    async with tenant_session(s.ctx, maker) as session:
        rows = list(await session.scalars(query))
        return [
            _out(d)
            for d in await svc.details(session, rows, await svc.context(session, s.brand_id))
        ]


class OpportunityCountOut(BaseModel):
    count: int


@router.get("/opportunities/count", response_model=OpportunityCountOut)
async def count_opportunities(
    s: Read,
    maker: Maker,
    status: OpportunityListStatus = "open",
    realm: OpportunityRealm | None = None,
) -> OpportunityCountOut:
    """How many ideas the same filters as the list cover."""
    query = (
        select(func.count())
        .select_from(ContentOpportunity)
        .where(*_opportunities_where(s.brand_id, status, realm))
    )
    async with tenant_session(s.ctx, maker) as session:
        return OpportunityCountOut(count=int(await session.scalar(query) or 0))


@router.post("/opportunities", response_model=OpportunityOut, status_code=201)
async def create_opportunity(body: OpportunityIn, s: Write, maker: Maker) -> OpportunityOut:
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        opportunity = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            topic=body.topic,
            description=body.description,
            risks=body.risks,
            links=svc.Links(body.objective_ids, body.audience_segment_ids, body.finding_ids),
            audience_fit=body.audience_fit,
            effort=body.effort,
            risk_level=body.risk_level,
            now=datetime.now(UTC),
        )
        return await _one(session, s, opportunity)


class TrendOpportunityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    relevance: Decimal = Field(
        ge=0,
        le=1,
        max_digits=3,
        decimal_places=2,
        description="A person's judgment of how relevant the trend is to the brand, 0 to 1.",
    )
    objective_ids: list[UUID] = Field(default_factory=list, max_length=svc.MAX_OBJECTIVES)
    audience_segment_ids: list[UUID] = Field(default_factory=list, max_length=svc.MAX_SEGMENTS)
    audience_fit: Rating | None = None
    effort: Rating | None = None
    risk_level: Rating | None = None


@router.post("/trends/{trend_id}/opportunity", response_model=OpportunityOut, status_code=201)
async def opportunity_from_trend(
    trend_id: UUID, body: TrendOpportunityIn, s: Write, maker: Maker
) -> OpportunityOut:
    """Cites the trend as research (a source and a finding) and makes a ``trend``
    opportunity linked to that finding; the trend becomes ``used``."""
    async with tenant_session(s.ctx, maker) as session:
        made = await from_trends.make(
            session,
            s.ctx,
            s.brand_id,
            trend_id,
            relevance=body.relevance,
            objective_ids=body.objective_ids,
            segment_ids=body.audience_segment_ids,
            audience_fit=body.audience_fit,
            effort=body.effort,
            risk_level=body.risk_level,
            now=datetime.now(UTC),
        )
        return await _one(session, s, made.opportunity)


class RefreshOpportunityIn(TrendOpportunityIn):
    relevance: Decimal = Field(
        ge=0,
        le=1,
        max_digits=3,
        decimal_places=2,
        description="A person's judgment of how much the page matters to the brand, 0 to 1.",
    )


@router.post(
    "/page-refreshes/{refresh_id}/opportunity", response_model=OpportunityOut, status_code=201
)
async def opportunity_from_page_refresh(
    refresh_id: UUID, body: RefreshOpportunityIn, s: Write, maker: Maker
) -> OpportunityOut:
    """Cites the page's before and after numbers as research (a source and a finding) and
    makes a ``refresh`` opportunity linked to that finding; the proposal becomes ``used``."""
    async with tenant_session(s.ctx, maker) as session:
        made = await from_refreshes.make(
            session,
            s.ctx,
            s.brand_id,
            refresh_id,
            relevance=body.relevance,
            objective_ids=body.objective_ids,
            segment_ids=body.audience_segment_ids,
            audience_fit=body.audience_fit,
            effort=body.effort,
            risk_level=body.risk_level,
            now=datetime.now(UTC),
        )
        return await _one(session, s, made.opportunity)


class QueryPageOpportunityIn(TrendOpportunityIn):
    relevance: Decimal = Field(
        ge=0,
        le=1,
        max_digits=3,
        decimal_places=2,
        description="A person's judgment of how much the search matters to the brand, 0 to 1.",
    )


@router.post(
    "/query-pages/{query_page_id}/opportunity", response_model=OpportunityOut, status_code=201
)
async def opportunity_from_query_page(
    query_page_id: UUID, body: QueryPageOpportunityIn, s: Write, maker: Maker
) -> OpportunityOut:
    """Cites the query and its pages as research (a source and a finding) and makes an
    ``overlap`` or ``gap`` opportunity linked to that finding; the signal becomes ``used``."""
    async with tenant_session(s.ctx, maker) as session:
        made = await from_query_pages.make(
            session,
            s.ctx,
            s.brand_id,
            query_page_id,
            relevance=body.relevance,
            objective_ids=body.objective_ids,
            segment_ids=body.audience_segment_ids,
            audience_fit=body.audience_fit,
            effort=body.effort,
            risk_level=body.risk_level,
            now=datetime.now(UTC),
        )
        return await _one(session, s, made.opportunity)


@router.get("/opportunities/{opportunity_id}", response_model=OpportunityOut)
async def get_opportunity(opportunity_id: UUID, s: Read, maker: Maker) -> OpportunityOut:
    async with tenant_session(s.ctx, maker) as session:
        opportunity = await svc.get(session, s.brand_id, opportunity_id)
        return await _one(session, s, opportunity)


@router.patch("/opportunities/{opportunity_id}", response_model=OpportunityOut)
async def update_opportunity(
    opportunity_id: UUID, body: OpportunityPatch, s: Write, maker: Maker
) -> OpportunityOut:
    changes = body.model_dump(exclude_unset=True)
    if "audience_segment_ids" in changes:
        changes["segment_ids"] = changes.pop("audience_segment_ids")
    for key in ("topic", "risks", "objective_ids", "segment_ids", "finding_ids"):
        if key in changes and changes[key] is None:
            changes.pop(key)  # null for a required field or a list means "leave as is"
    async with tenant_session(s.ctx, maker) as session:
        opportunity = await svc.update(
            session, s.ctx, s.brand_id, opportunity_id, changes, now=datetime.now(UTC)
        )
        return await _one(session, s, opportunity)


@router.post("/opportunities/{opportunity_id}/status", response_model=OpportunityOut)
async def set_opportunity_status(
    opportunity_id: UUID, body: OpportunityStatusIn, s: Write, maker: Maker
) -> OpportunityOut:
    async with tenant_session(s.ctx, maker) as session:
        opportunity = await svc.set_status(
            session,
            s.ctx,
            s.brand_id,
            opportunity_id,
            status=body.status,
            reason=body.reason,
            now=datetime.now(UTC),
        )
        return await _one(session, s, opportunity)


@router.post("/opportunities/rescore", response_model=RescoreOut)
async def rescore_opportunities(s: Write, maker: Maker) -> RescoreOut:
    """Brings every open opportunity's stored score up to date."""
    async with tenant_session(s.ctx, maker) as session:
        changed = await svc.rescore_open(
            session, s.ctx, s.brand_id, trigger="requested", now=datetime.now(UTC)
        )
        return RescoreOut(rescored=changed)


@router.get("/opportunity-weights", response_model=OpportunityWeightsOut)
async def get_weights(s: Read, maker: Maker) -> OpportunityWeightsOut:
    async with tenant_session(s.ctx, maker) as session:
        return _weights_out(await svc.factor_weights(session, s.brand_id))


@router.put("/opportunity-weights", response_model=OpportunityWeightsSaved)
async def set_weights(
    body: OpportunityWeightsIn, s: Write, maker: Maker
) -> OpportunityWeightsSaved:
    """Saves a new version and rescores the open opportunities with it."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        weights, changed = await svc.set_factor_weights(
            session,
            s.ctx,
            s.brand_id,
            {str(k): v for k, v in body.raw.items()},
            now=datetime.now(UTC),
        )
        return OpportunityWeightsSaved(**_weights_out(weights).model_dump(), rescored=changed)


@router.post("/opportunity-weights/preview", response_model=OpportunityPreviewOut)
async def preview_weights(
    body: OpportunityWeightsIn,
    s: Read,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> OpportunityPreviewOut:
    """How the open opportunities would score and rank with these weights. Nothing is saved."""
    async with tenant_session(s.ctx, maker) as session:
        weights, ranked = await svc.preview(
            session, s.brand_id, {str(k): v for k, v in body.raw.items()}, limit=limit
        )
        current_objectives = (await svc.objective_weights(session, s.brand_id)).version
    return OpportunityPreviewOut(
        weights=cast(dict[FactorKey, Decimal], weights),
        opportunities=[
            OpportunityPreviewItem(
                id=d.opportunity.id,
                topic=d.opportunity.topic,
                status=cast(Status, d.opportunity.status),
                current=d.opportunity.score,
                preview=OpportunityScoreOut(
                    label=scoring.LABEL,
                    methodology=d.fresh.methodology,
                    status=d.fresh.status,
                    value=d.fresh.value,
                    reason=d.fresh.reason,
                    coverage=d.fresh.coverage,
                    weights_version=None,
                    objective_weights_version=current_objectives,
                    scored_at=None,
                    stale=False,
                    factors=_factors(d.fresh.breakdown),
                ),
            )
            for d in ranked
        ],
    )


# --- suggestions from the opportunity analyst (backlog 3.3.3) -------------------------------


class OpportunitySuggestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    focus: str | None = Field(
        default=None,
        max_length=500,
        description="What the opportunities should be about; the agent reads the brand's "
        f"{MAX_SUGGESTION_FINDINGS} most relevant active findings either way.",
    )


class OpportunityCandidateOut(BaseModel):
    """One opportunity the agent proposed. It becomes an opportunity, scored by code, only
    when a person accepts it."""

    index: int
    topic: str
    description: str
    risks: list[str]
    finding_ids: list[UUID]
    objective_ids: list[UUID]
    audience_segment_ids: list[UUID]
    issues: list[str] = Field(description="Why it cannot be accepted.")
    warnings: list[str] = Field(description="What a person should check before accepting.")
    status: Literal["pending", "accepted", "rejected"]
    opportunity_id: UUID | None
    decided_by: UUID | None
    decided_at: datetime | None
    note: str | None


class OpportunitySuggestionOut(BaseModel):
    """``reason`` says why a request failed (for example: the opportunity analyst has no
    active version yet)."""

    id: UUID
    focus: str | None
    status: Literal["requested", "analysing", "answered", "failed"]
    reason: str | None
    finding_ids: list[UUID]
    summary: str | None
    gaps: list[str]
    confidence: Literal["low", "medium", "high"] | None
    candidates: list[OpportunityCandidateOut]
    agent_execution_id: UUID | None
    requested_by: UUID
    data_realm: str
    created_at: datetime
    finished_at: datetime | None


class OpportunityCandidateRejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=500)


def _candidate_out(index: int, c: dict[str, Any]) -> OpportunityCandidateOut:
    return OpportunityCandidateOut(
        index=index,
        topic=c["topic"],
        description=c["description"],
        risks=c["risks"],
        finding_ids=c["finding_ids"],
        objective_ids=c["objective_ids"],
        audience_segment_ids=c["segment_ids"],
        issues=c.get("issues", []),
        warnings=c.get("warnings", []),
        status=c["status"],
        opportunity_id=c.get("opportunity_id"),
        decided_by=c.get("decided_by"),
        decided_at=c.get("decided_at"),
        note=c.get("note"),
    )


def _suggestion_out(row: OpportunitySuggestion) -> OpportunitySuggestionOut:
    return OpportunitySuggestionOut(
        id=row.id,
        focus=row.focus,
        status=cast(Any, row.status),
        reason=row.reason,
        finding_ids=row.finding_ids,
        summary=row.summary,
        gaps=row.gaps,
        confidence=cast(Any, row.confidence),
        candidates=[_candidate_out(i, c) for i, c in enumerate(row.candidates)],
        agent_execution_id=row.agent_execution_id,
        requested_by=row.requested_by,
        data_realm=row.data_realm,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


@router.post("/opportunity-suggestions", response_model=OpportunitySuggestionOut, status_code=202)
async def ask_for_suggestions(
    body: OpportunitySuggestionIn, s: Write, maker: Maker
) -> OpportunitySuggestionOut:
    """Queues a request for the opportunity analyst. Poll it until it leaves ``requested``
    and ``analysing``."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        row = await suggestions.ask(session, s.ctx, s.brand_id, focus=body.focus)
        await session.refresh(row)
        return _suggestion_out(row)


@router.get("/opportunity-suggestions", response_model=list[OpportunitySuggestionOut])
async def list_suggestions(
    s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[OpportunitySuggestionOut]:
    async with tenant_session(s.ctx, maker) as session:
        rows = await suggestions.listed(session, s.brand_id, limit=limit)
        return [_suggestion_out(r) for r in rows]


@router.get("/opportunity-suggestions/{suggestion_id}", response_model=OpportunitySuggestionOut)
async def get_suggestion(suggestion_id: UUID, s: Read, maker: Maker) -> OpportunitySuggestionOut:
    async with tenant_session(s.ctx, maker) as session:
        return _suggestion_out(await suggestions.get(session, s.brand_id, suggestion_id))


@router.post(
    "/opportunity-suggestions/{suggestion_id}/candidates/{index}/accept",
    response_model=OpportunitySuggestionOut,
)
async def accept_candidate(
    suggestion_id: UUID, index: int, s: Write, maker: Maker
) -> OpportunitySuggestionOut:
    """Records the candidate as an opportunity in your name, scored by code; the opportunity
    names the agent's run."""
    async with tenant_session(s.ctx, maker) as session:
        row, _ = await suggestions.accept(
            session, s.ctx, s.brand_id, suggestion_id, index, datetime.now(UTC)
        )
        await session.refresh(row)
        return _suggestion_out(row)


@router.post(
    "/opportunity-suggestions/{suggestion_id}/candidates/{index}/reject",
    response_model=OpportunitySuggestionOut,
)
async def reject_candidate(
    suggestion_id: UUID,
    index: int,
    body: OpportunityCandidateRejectIn,
    s: Write,
    maker: Maker,
) -> OpportunitySuggestionOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await suggestions.reject(
            session, s.ctx, s.brand_id, suggestion_id, index, body.note, datetime.now(UTC)
        )
        await session.refresh(row)
        return _suggestion_out(row)
