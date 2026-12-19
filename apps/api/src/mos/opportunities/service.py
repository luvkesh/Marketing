"""Content opportunities: record, link, score, rank and decide (backlog 3.3.1).

Scores are computed in code (``mos.opportunities.scoring``), never by a model, from what is
stored: the objectives' current weights, the grades of the linked findings that are still
active, and a person's ratings. Each scoring stores the breakdown with the methodology and
the weight versions it used. Open opportunities (new, accepted) are rescored when they are
edited and when the brand's factor weights change; a rejected or planned one keeps the score
it had. Objective weights and findings can change after a scoring, so reads compare the
stored score with a fresh one and say when it is out of date.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audience.models import AudienceSegment
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.objectives.models import BusinessObjective, ObjectiveWeight, ObjectiveWeightSet
from mos.objectives.weights import WeightError, display_percentages, normalize
from mos.opportunities import scoring
from mos.opportunities.models import (
    OPEN_STATUSES,
    ContentOpportunity,
    OpportunityAudience,
    OpportunityFinding,
    OpportunityObjective,
    OpportunityWeightSet,
)
from mos.research.models import ResearchFinding
from mos.research.service import org_realm

MAX_OBJECTIVES = 10
MAX_SEGMENTS = 10
MAX_FINDINGS = 20
# Who may move an opportunity where. Planned goes back to accepted when a plan drops it.
TRANSITIONS: dict[str, frozenset[str]] = {
    "new": frozenset({"accepted", "rejected"}),
    "accepted": frozenset({"rejected", "planned"}),
    "rejected": frozenset({"new"}),
    "planned": frozenset({"accepted"}),
}


@dataclass
class Links:
    objective_ids: list[UUID] = field(default_factory=list)
    segment_ids: list[UUID] = field(default_factory=list)
    finding_ids: list[UUID] = field(default_factory=list)


@dataclass(frozen=True)
class FactorWeights:
    """The brand's current factor weights; version 0 is the methodology's defaults."""

    version: int
    raw: dict[str, int]
    normalized: dict[str, Decimal]

    def display(self) -> dict[str, Decimal]:
        return display_percentages(self.normalized)


@dataclass(frozen=True)
class ObjectiveWeights:
    version: int | None
    # Active objectives only: an objective paused after its weights were set serves nothing.
    weights: dict[UUID, Decimal] | None


@dataclass(frozen=True)
class Context:
    """Everything a brand's scores are computed from, read once per request."""

    factors: FactorWeights
    objectives: ObjectiveWeights


@dataclass(frozen=True)
class Detail:
    opportunity: ContentOpportunity
    links: Links
    grades: list[str]
    fresh: scoring.Score
    stale: bool


def _unique(ids: Sequence[UUID], what: str, limit: int) -> list[UUID]:
    if len(set(ids)) != len(ids):
        raise ProblemError(422, "duplicate_link", f"each {what} may be linked once")
    if len(ids) > limit:
        raise ProblemError(422, "too_many_links", f"at most {limit} {what}s")
    return list(ids)


async def factor_weights(session: AsyncSession, brand_id: UUID) -> FactorWeights:
    current = await session.scalar(
        select(OpportunityWeightSet).where(
            OpportunityWeightSet.brand_id == brand_id, OpportunityWeightSet.is_current
        )
    )
    if current is None:
        return FactorWeights(0, dict(scoring.DEFAULT_RAW), scoring.default_weights())
    return FactorWeights(
        current.version,
        {k: int(v) for k, v in current.raw.items()},
        {k: Decimal(v) for k, v in current.normalized.items()},
    )


async def objective_weights(session: AsyncSession, brand_id: UUID) -> ObjectiveWeights:
    current = await session.scalar(
        select(ObjectiveWeightSet).where(
            ObjectiveWeightSet.brand_id == brand_id, ObjectiveWeightSet.is_current
        )
    )
    if current is None:
        return ObjectiveWeights(None, None)
    rows = await session.execute(
        select(ObjectiveWeight.objective_id, ObjectiveWeight.normalized_weight)
        .join(BusinessObjective, BusinessObjective.id == ObjectiveWeight.objective_id)
        .where(ObjectiveWeight.weight_set_id == current.id, BusinessObjective.status == "active")
    )
    return ObjectiveWeights(current.version, {oid: w for oid, w in rows.all()})


async def context(session: AsyncSession, brand_id: UUID) -> Context:
    return Context(
        await factor_weights(session, brand_id), await objective_weights(session, brand_id)
    )


async def links_of(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, Links]:
    out: dict[UUID, Links] = {i: Links() for i in ids}
    if not ids:
        return out
    for oid, objective in await session.execute(
        select(OpportunityObjective.opportunity_id, OpportunityObjective.objective_id)
        .where(OpportunityObjective.opportunity_id.in_(ids))
        .order_by(OpportunityObjective.objective_id)
    ):
        out[oid].objective_ids.append(objective)
    for oid, segment in await session.execute(
        select(OpportunityAudience.opportunity_id, OpportunityAudience.segment_id)
        .where(OpportunityAudience.opportunity_id.in_(ids))
        .order_by(OpportunityAudience.segment_id)
    ):
        out[oid].segment_ids.append(segment)
    for oid, finding in await session.execute(
        select(OpportunityFinding.opportunity_id, OpportunityFinding.finding_id)
        .where(OpportunityFinding.opportunity_id.in_(ids))
        .order_by(OpportunityFinding.finding_id)
    ):
        out[oid].finding_ids.append(finding)
    return out


async def _findings(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, ResearchFinding]:
    if not ids:
        return {}
    return {
        f.id: f
        for f in await session.scalars(select(ResearchFinding).where(ResearchFinding.id.in_(ids)))
    }


def _inputs(
    opportunity: ContentOpportunity,
    links: Links,
    findings: Mapping[UUID, ResearchFinding],
    ctx: Context,
) -> tuple[scoring.Inputs, list[str]]:
    grades = sorted(
        findings[i].evidence_grade
        for i in links.finding_ids
        if i in findings and findings[i].status == "active"
    )
    inputs = scoring.Inputs(
        objective_weights=ctx.objectives.weights,
        objective_ids=links.objective_ids,
        audience_fit=opportunity.audience_fit,
        finding_grades=grades,
        effort=opportunity.effort,
        risk=opportunity.risk_level,
    )
    return inputs, grades


def _apply(
    opportunity: ContentOpportunity, result: scoring.Score, ctx: Context, now: datetime
) -> None:
    opportunity.score_status = result.status
    opportunity.score = result.value
    opportunity.score_reason = result.reason
    opportunity.coverage = result.coverage
    opportunity.score_breakdown = result.breakdown
    opportunity.scoring_model_version = result.methodology
    opportunity.weights_version = ctx.factors.version
    opportunity.objective_weights_version = ctx.objectives.version
    opportunity.scored_at = now


def is_stale(opportunity: ContentOpportunity, fresh: scoring.Score, ctx: Context) -> bool:
    """An open opportunity whose stored score differs from what it would score now."""
    if opportunity.status not in OPEN_STATUSES:
        return False
    return (
        opportunity.scoring_model_version != fresh.methodology
        or opportunity.weights_version != ctx.factors.version
        or opportunity.objective_weights_version != ctx.objectives.version
        or opportunity.score_status != fresh.status
        or opportunity.score != fresh.value
        or opportunity.coverage != fresh.coverage
        or opportunity.score_breakdown != fresh.breakdown
    )


async def details(
    session: AsyncSession, opportunities: Sequence[ContentOpportunity], ctx: Context
) -> list[Detail]:
    links = await links_of(session, [o.id for o in opportunities])
    findings = await _findings(
        session, sorted({f for lk in links.values() for f in lk.finding_ids})
    )
    out = []
    for o in opportunities:
        inputs, grades = _inputs(o, links[o.id], findings, ctx)
        fresh = scoring.score(inputs, ctx.factors.normalized)
        out.append(Detail(o, links[o.id], grades, fresh, is_stale(o, fresh, ctx)))
    return out


async def _check_links(
    session: AsyncSession, brand_id: UUID, links: Links, audience_fit: int | None
) -> list[ResearchFinding]:
    _unique(links.objective_ids, "objective", MAX_OBJECTIVES)
    _unique(links.segment_ids, "audience segment", MAX_SEGMENTS)
    _unique(links.finding_ids, "finding", MAX_FINDINGS)
    if links.objective_ids:
        found = set(
            await session.scalars(
                select(BusinessObjective.id).where(
                    BusinessObjective.id.in_(links.objective_ids),
                    BusinessObjective.brand_id == brand_id,
                )
            )
        )
        missing = [str(i) for i in links.objective_ids if i not in found]
        if missing:
            raise ProblemError(
                422, "objective_not_found", "unknown objective for this brand", missing
            )
    if links.segment_ids:
        found = set(
            await session.scalars(
                select(AudienceSegment.id).where(
                    AudienceSegment.id.in_(links.segment_ids),
                    AudienceSegment.brand_id == brand_id,
                    AudienceSegment.status != "archived",
                )
            )
        )
        missing = [str(i) for i in links.segment_ids if i not in found]
        if missing:
            raise ProblemError(
                422, "segment_not_found", "unknown audience segment for this brand", missing
            )
    if audience_fit is not None and not links.segment_ids:
        raise ProblemError(
            422,
            "audience_fit_needs_segment",
            "link the audience segments the fit rating is about",
        )
    findings = list(
        await session.scalars(
            select(ResearchFinding).where(
                ResearchFinding.id.in_(links.finding_ids), ResearchFinding.brand_id == brand_id
            )
        )
        if links.finding_ids
        else []
    )
    known = {f.id: f for f in findings}
    missing = [str(i) for i in links.finding_ids if i not in known]
    if missing:
        raise ProblemError(422, "finding_not_found", "unknown finding for this brand", missing)
    archived = [str(i) for i in links.finding_ids if known[i].status != "active"]
    if archived:
        raise ProblemError(422, "finding_archived", "archived findings cannot be linked", archived)
    return findings


def realm_of(org: str, findings: Sequence[ResearchFinding]) -> str:
    """Live only when the organization and every linked finding are; demo wins over test."""
    realms = {org} | {f.data_realm for f in findings}
    if realms == {"live"}:
        return "live"
    return "demo" if "demo" in realms else "test"


async def _replace_links(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, opportunity_id: UUID, links: Links
) -> None:
    for model in (OpportunityObjective, OpportunityAudience, OpportunityFinding):
        await session.execute(delete(model).where(model.opportunity_id == opportunity_id))
    common = {"organization_id": ctx.org_id, "brand_id": brand_id, "opportunity_id": opportunity_id}
    session.add_all(OpportunityObjective(**common, objective_id=i) for i in links.objective_ids)
    session.add_all(OpportunityAudience(**common, segment_id=i) for i in links.segment_ids)
    session.add_all(OpportunityFinding(**common, finding_id=i) for i in links.finding_ids)
    await session.flush()


async def _rescore(
    session: AsyncSession, opportunity: ContentOpportunity, ctx: Context, now: datetime
) -> scoring.Score:
    (detail,) = await details(session, [opportunity], ctx)
    _apply(opportunity, detail.fresh, ctx, now)
    await session.flush()
    return detail.fresh


def _audit_score(opportunity: ContentOpportunity) -> dict[str, Any]:
    return {
        "score": None if opportunity.score is None else str(opportunity.score),
        "score_status": opportunity.score_status,
        "coverage": str(opportunity.coverage),
        "methodology": opportunity.scoring_model_version,
        "weights_version": opportunity.weights_version,
        "objective_weights_version": opportunity.objective_weights_version,
    }


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    topic: str,
    description: str | None,
    risks: list[str],
    links: Links,
    audience_fit: int | None,
    effort: int | None,
    risk_level: int | None,
    now: datetime,
    proposed_by_execution_id: UUID | None = None,
    trend_signal_id: UUID | None = None,
    page_refresh_signal_id: UUID | None = None,
    query_page: tuple[str, UUID] | None = None,
) -> ContentOpportunity:
    """``proposed_by_execution_id``: the opportunity analyst's run whose candidate a person
    accepted. Such an opportunity must rest on at least one finding (backlog 3.3.3).
    ``trend_signal_id``: made from that trend (kind ``trend``, ``mos.opportunities.trends``).
    ``page_refresh_signal_id``: made from that page's decline (kind ``refresh``,
    ``mos.opportunities.refreshes``).
    ``query_page``: (``overlap`` or ``gap``, signal id), made from a query the site's pages
    compete for or that no page fits (``mos.opportunities.query_pages``)."""
    made_from = [trend_signal_id, page_refresh_signal_id, query_page]
    if sum(1 for m in made_from if m is not None) > 1:
        raise ValueError("an opportunity is made from one signal")
    kind = "topic"
    if trend_signal_id is not None:
        kind = "trend"
    elif page_refresh_signal_id is not None:
        kind = "refresh"
    elif query_page is not None:
        kind = query_page[0]
    if proposed_by_execution_id is not None and not links.finding_ids:
        raise ProblemError(
            422, "finding_required", "an opportunity an agent proposed must link a finding"
        )
    findings = await _check_links(session, brand_id, links, audience_fit)
    scores = await context(session, brand_id)
    opportunity = ContentOpportunity(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        kind=kind,
        query_page_signal_id=query_page[1] if query_page is not None else None,
        trend_signal_id=trend_signal_id,
        page_refresh_signal_id=page_refresh_signal_id,
        topic=topic,
        description=description,
        risks=risks,
        audience_fit=audience_fit,
        effort=effort,
        risk_level=risk_level,
        status="new",
        data_realm=realm_of(await org_realm(session, ctx), findings),
        created_by_type="user" if ctx.actor_type == "user" else "agent",
        created_by_id=ctx.actor_id,
        proposed_by_execution_id=proposed_by_execution_id,
    )
    # A placeholder until the links exist; replaced by _rescore before the flush ends.
    _apply(opportunity, scoring.Score("unavailable", None, "pending", Decimal(0), []), scores, now)
    session.add(opportunity)
    await session.flush()
    await _replace_links(session, ctx, brand_id, opportunity.id, links)
    await _rescore(session, opportunity, scores, now)
    await audit.record(
        session,
        ctx,
        "opportunity.created",
        "content_opportunity",
        opportunity.id,
        {
            "brand_id": str(brand_id),
            "realm": opportunity.data_realm,
            "objectives": len(links.objective_ids),
            "segments": len(links.segment_ids),
            "findings": len(links.finding_ids),
            "proposed_by_execution_id": proposed_by_execution_id and str(proposed_by_execution_id),
            "trend_signal_id": trend_signal_id and str(trend_signal_id),
            "page_refresh_signal_id": page_refresh_signal_id and str(page_refresh_signal_id),
            "query_page_signal_id": None if query_page is None else str(query_page[1]),
            **_audit_score(opportunity),
        },
    )
    return opportunity


async def get(session: AsyncSession, brand_id: UUID, opportunity_id: UUID) -> ContentOpportunity:
    opportunity = await session.get(ContentOpportunity, opportunity_id)
    if opportunity is None or opportunity.brand_id != brand_id:
        raise not_found("opportunity")
    return opportunity


async def update(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    opportunity_id: UUID,
    changes: dict[str, Any],
    *,
    now: datetime,
) -> ContentOpportunity:
    """Edits an open opportunity and rescores it. ``changes`` holds only the fields given;
    link lists replace the current links."""
    opportunity = await session.get(ContentOpportunity, opportunity_id, with_for_update=True)
    if opportunity is None or opportunity.brand_id != brand_id:
        raise not_found("opportunity")
    if opportunity.status not in OPEN_STATUSES:
        raise ProblemError(
            409, "opportunity_closed", f"a {opportunity.status} opportunity cannot be edited"
        )
    current = (await links_of(session, [opportunity.id]))[opportunity.id]
    links = Links(
        changes.pop("objective_ids", current.objective_ids),
        changes.pop("segment_ids", current.segment_ids),
        changes.pop("finding_ids", current.finding_ids),
    )
    fit = changes.get("audience_fit", opportunity.audience_fit)
    # Findings archived since they were linked may stay; newly linked ones must be active.
    added = [i for i in links.finding_ids if i not in current.finding_ids]
    kept = [i for i in links.finding_ids if i in current.finding_ids]
    findings = await _check_links(
        session, brand_id, Links(links.objective_ids, links.segment_ids, added), fit
    )
    findings += list((await _findings(session, kept)).values())
    for key, value in changes.items():
        setattr(opportunity, key, value)
    opportunity.data_realm = realm_of(await org_realm(session, ctx), findings)
    await _replace_links(session, ctx, brand_id, opportunity.id, links)
    await _rescore(session, opportunity, await context(session, brand_id), now)
    await audit.record(
        session,
        ctx,
        "opportunity.updated",
        "content_opportunity",
        opportunity.id,
        {
            "brand_id": str(brand_id),
            "fields": sorted(changes),
            "links": {
                "objectives": len(links.objective_ids),
                "segments": len(links.segment_ids),
                "findings": len(links.finding_ids),
            },
            **_audit_score(opportunity),
        },
    )
    return opportunity


async def set_status(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    opportunity_id: UUID,
    *,
    status: str,
    reason: str | None,
    now: datetime,
) -> ContentOpportunity:
    opportunity = await session.get(ContentOpportunity, opportunity_id, with_for_update=True)
    if opportunity is None or opportunity.brand_id != brand_id:
        raise not_found("opportunity")
    if status not in TRANSITIONS[opportunity.status]:
        raise ProblemError(
            409,
            "invalid_transition",
            f"a {opportunity.status} opportunity cannot become {status}",
            {"allowed": sorted(TRANSITIONS[opportunity.status])},
        )
    if status == "rejected" and not reason:
        raise ProblemError(422, "reason_required", "say why the opportunity is rejected")
    previous = opportunity.status
    opportunity.status = status
    opportunity.status_reason = reason
    if status in OPEN_STATUSES:
        # Reopened: score it on today's weights and findings.
        await _rescore(session, opportunity, await context(session, brand_id), now)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "opportunity.status_changed",
        "content_opportunity",
        opportunity.id,
        {"brand_id": str(brand_id), "from": previous, "to": status, "reason": reason},
    )
    return opportunity


async def rescore_open(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, trigger: str, now: datetime
) -> int:
    """Rescores every open opportunity of the brand; returns how many changed."""
    await session.execute(text("SELECT id FROM brand WHERE id = :b FOR UPDATE"), {"b": brand_id})
    scores = await context(session, brand_id)
    rows = list(
        await session.scalars(
            select(ContentOpportunity)
            .where(
                ContentOpportunity.brand_id == brand_id,
                ContentOpportunity.status.in_(OPEN_STATUSES),
            )
            .order_by(ContentOpportunity.id)
            .with_for_update()
        )
    )
    changed = 0
    for detail in await details(session, rows, scores):
        if detail.stale:
            _apply(detail.opportunity, detail.fresh, scores, now)
            changed += 1
    await session.flush()
    await audit.record(
        session,
        ctx,
        "opportunity.rescored",
        "brand",
        brand_id,
        {
            "trigger": trigger,
            "open": len(rows),
            "changed": changed,
            "methodology": scoring.METHODOLOGY,
            "weights_version": scores.factors.version,
            "objective_weights_version": scores.objectives.version,
        },
    )
    return changed


def check_weights(raw: dict[str, int]) -> dict[str, Decimal]:
    if set(raw) != set(scoring.FACTOR_KEYS):
        raise ProblemError(
            422,
            "weights_must_cover_factors",
            "give a weight for every factor and nothing else",
            {
                "missing": sorted(set(scoring.FACTOR_KEYS) - set(raw)),
                "unexpected": sorted(set(raw) - set(scoring.FACTOR_KEYS)),
            },
        )
    try:
        return normalize(raw)
    except WeightError as exc:
        raise ProblemError(422, "invalid_weights", str(exc)) from exc


async def set_factor_weights(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, raw: dict[str, int], *, now: datetime
) -> tuple[FactorWeights, int]:
    """Saves a new version of the brand's factor weights and rescores open opportunities."""
    normalized = check_weights(raw)
    await session.execute(text("SELECT id FROM brand WHERE id = :b FOR UPDATE"), {"b": brand_id})
    previous = await session.scalar(
        select(OpportunityWeightSet).where(
            OpportunityWeightSet.brand_id == brand_id, OpportunityWeightSet.is_current
        )
    )
    if previous is not None:
        previous.is_current = False
        await session.flush()
    weights = OpportunityWeightSet(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        version=previous.version + 1 if previous else 1,
        is_current=True,
        raw=dict(raw),
        normalized={k: str(v) for k, v in normalized.items()},
        created_by_id=ctx.user_id,
    )
    session.add(weights)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "opportunity_weights.versioned",
        "opportunity_weight_set",
        weights.id,
        {"version": weights.version, "raw": raw, "normalized": weights.normalized},
    )
    changed = await rescore_open(session, ctx, brand_id, trigger="weights_changed", now=now)
    return await factor_weights(session, brand_id), changed


async def preview(
    session: AsyncSession, brand_id: UUID, raw: dict[str, int], *, limit: int
) -> tuple[dict[str, Decimal], list[Detail]]:
    """How the open opportunities would score and rank with other weights. Nothing is saved."""
    normalized = check_weights(raw)
    current = await context(session, brand_id)
    trial = Context(FactorWeights(-1, raw, normalized), current.objectives)
    rows = list(
        await session.scalars(
            select(ContentOpportunity).where(
                ContentOpportunity.brand_id == brand_id,
                ContentOpportunity.status.in_(OPEN_STATUSES),
            )
        )
    )
    ranked = sorted(
        await details(session, rows, trial), key=lambda d: rank_key(d.fresh, d.opportunity)
    )
    return normalized, ranked[:limit]


def rank_key(result: scoring.Score, opportunity: ContentOpportunity) -> tuple[Any, ...]:
    """Scored first, highest score, then more coverage, then oldest."""
    scored = result.value is not None
    return (
        not scored,
        -(result.value or Decimal(0)),
        -result.coverage,
        opportunity.created_at,
        opportunity.id,
    )
