"""Recording sources and findings (backlog 3.1.1). Every write is audited; nothing here
calls a model. Sources are immutable once recorded; findings are archived, never deleted."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.knowledge.models import VERIFIED_STATUSES, KnowledgeDocument
from mos.measurement import search_queries
from mos.measurement.models import MetricCalculation
from mos.measurement.registry import registry
from mos.research.models import GRADES, ResearchFinding, ResearchFindingSource, ResearchSource
from mos.tenancy.models import Organization

# The best grade a finding may claim from a source of each kind: a person's citation of
# something they read, or a public page the worker fetched for them, is secondary evidence
# at best (C); the brand's own documents are B; a KPI calculation depends on how its value
# was obtained (``metric_grade``).
GRADE_CAPS: dict[str, str] = {"reference": "C", "knowledge_document": "B", "web_page": "C"}
# Measured or calculated from measured inputs: primary evidence (A). Estimates and proxies
# are weaker (C), forecasts weakest (D). A provisional value (the platform may still revise
# it) is at most B.
CLASSIFICATION_GRADES: dict[str, str] = {
    "measured": "A",
    "calculated": "A",
    "estimated": "C",
    "proxy": "C",
    "forecast": "D",
}
MAX_CITATIONS = 20
# Clocks drift; a retrieval date a little ahead is accepted, a future one is not.
CLOCK_SKEW = timedelta(minutes=5)


@dataclass(frozen=True)
class Citation:
    source_id: UUID
    locator: str | None = None
    quote: str | None = None


@dataclass(frozen=True)
class Cited:
    link: ResearchFindingSource
    source: ResearchSource


def best_grade(sources: Sequence[ResearchSource]) -> str:
    """The strongest grade these sources can support."""
    return min((s.max_grade for s in sources), key=GRADES.index)


def metric_grade(calculation: MetricCalculation) -> str:
    grade = CLASSIFICATION_GRADES[calculation.classification]
    if calculation.provisional:
        grade = max(grade, "B", key=GRADES.index)
    return grade


def calculation_hash(calculation: MetricCalculation) -> str:
    """SHA-256 of what the calculation states and what it used, in a stable form."""
    content = {
        "kpi": [calculation.kpi_key, calculation.kpi_version],
        "scope": calculation.scope,
        "period": [calculation.period_start.isoformat(), calculation.period_end.isoformat()],
        "value": None if calculation.value is None else str(calculation.value),
        "unit": calculation.unit,
        "currency": calculation.currency,
        "classification": calculation.classification,
        "provisional": calculation.provisional,
        "inputs": calculation.inputs,
        "realm": calculation.data_realm,
    }
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def realm_of(sources: Sequence[ResearchSource]) -> str:
    """Live only when every source is live; demo wins over test."""
    realms = {s.data_realm for s in sources}
    if realms == {"live"}:
        return "live"
    return "demo" if "demo" in realms else "test"


async def org_realm(session: AsyncSession, ctx: OrgContext) -> str:
    org = await session.get(Organization, ctx.org_id)
    if org is None:
        raise not_found("organization")
    return org.data_realm


async def record_source(
    session: AsyncSession, ctx: OrgContext, source: ResearchSource
) -> ResearchSource:
    session.add(source)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.source_added",
        "research_source",
        source.id,
        {"brand_id": str(source.brand_id), "kind": source.kind, "realm": source.data_realm},
    )
    return source


async def add_reference(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    title: str,
    url: str | None,
    publisher: str | None,
    retrieved_at: datetime,
    excerpt: str | None,
    now: datetime,
) -> ResearchSource:
    """A citation a person records: where (a link or a publisher) and when they read it."""
    if url is None and publisher is None:
        raise ProblemError(422, "source_needs_origin", "give the source's link or publisher")
    if retrieved_at > now + CLOCK_SKEW:
        raise ProblemError(422, "retrieved_in_future", "the retrieval date is in the future")
    return await record_source(
        session,
        ctx,
        ResearchSource(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            kind="reference",
            max_grade=GRADE_CAPS["reference"],
            title=title,
            url=url,
            publisher=publisher,
            retrieved_at=retrieved_at,
            excerpt=excerpt,
            data_realm=await org_realm(session, ctx),
            created_by_type="user",
            created_by_id=ctx.user_id,
        ),
    )


async def add_document(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    document_id: UUID,
    excerpt: str | None,
) -> ResearchSource:
    """A document in the brand's knowledge base, as it was verified on upload."""
    document = await session.get(KnowledgeDocument, document_id)
    if document is None or document.brand_id != brand_id:
        raise not_found("document")
    if document.status not in VERIFIED_STATUSES:
        raise ProblemError(
            409, "document_not_verified", "only a verified document can be cited", document.status
        )
    return await record_source(
        session,
        ctx,
        ResearchSource(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            kind="knowledge_document",
            max_grade=GRADE_CAPS["knowledge_document"],
            title=document.title,
            retrieved_at=document.created_at,
            content_hash=document.sha256,
            excerpt=excerpt,
            knowledge_document_id=document.id,
            data_realm=await org_realm(session, ctx),
            created_by_type="user",
            created_by_id=ctx.user_id,
        ),
    )


async def add_metric(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    calculation_id: UUID,
    excerpt: str | None,
) -> ResearchSource:
    """A stored KPI calculation of the brand, as it was computed (its value, period and the
    observations it used). An unavailable value is no evidence and cannot be cited."""
    calculation = await session.get(MetricCalculation, calculation_id)
    if calculation is None or calculation.brand_id != brand_id:
        raise not_found("calculation")
    if calculation.status != "ok":
        raise ProblemError(
            409,
            "calculation_unavailable",
            "an unavailable value cannot be cited",
            calculation.reason,
        )
    kpi = registry().get(calculation.kpi_key, calculation.kpi_version)
    name = kpi.name if kpi is not None else calculation.kpi_key
    period = f"{calculation.period_start.isoformat()} to {calculation.period_end.isoformat()}"
    return await record_source(
        session,
        ctx,
        ResearchSource(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            kind="metric_calculation",
            max_grade=metric_grade(calculation),
            title=f"{name}, {period}",
            publisher="Measurement",
            retrieved_at=calculation.computed_at,
            content_hash=calculation_hash(calculation),
            excerpt=excerpt,
            metric_calculation_id=calculation.id,
            data_realm=calculation.data_realm,
            created_by_type="user" if ctx.actor_type == "user" else "agent",
            created_by_id=ctx.actor_id,
        ),
    )


async def add_query_report(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    report_id: UUID,
    excerpt: str | None,
) -> ResearchSource:
    """A stored Search Console query report of the brand, as measurement computed it. Its
    counts are measured (A); a provisional report (the source may still revise the numbers)
    is at most B."""
    report = await search_queries.get_report(session, brand_id, report_id)
    period = f"{report.period_start.isoformat()} to {report.period_end.isoformat()}"
    return await record_source(
        session,
        ctx,
        ResearchSource(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            kind="search_query_report",
            max_grade="B" if report.provisional else "A",
            title=f"Search queries, {period}",
            publisher="Measurement (Search Console)",
            retrieved_at=report.computed_at,
            content_hash=report.content_hash,
            excerpt=excerpt,
            search_query_report_id=report.id,
            data_realm=report.data_realm,
            created_by_type="user" if ctx.actor_type == "user" else "agent",
            created_by_id=ctx.actor_id,
        ),
    )


async def create_finding(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    topic: str,
    summary: str,
    relevance: Decimal,
    evidence_grade: str,
    citations: Sequence[Citation],
    proposed_by_execution_id: UUID | None = None,
) -> tuple[ResearchFinding, list[Cited]]:
    """Records a finding citing sources of the same brand. Refused without a source (P3 exit
    criterion 1), or graded above what its sources support. ``proposed_by_execution_id``
    names the research agent's run when a person accepts its proposal."""
    if not citations:
        raise ProblemError(422, "finding_needs_source", "a finding must cite at least one source")
    if len(citations) > MAX_CITATIONS:
        raise ProblemError(422, "too_many_sources", f"at most {MAX_CITATIONS} sources")
    ids = [c.source_id for c in citations]
    if len(set(ids)) != len(ids):
        raise ProblemError(422, "duplicate_source", "each source may be cited once")
    found = {
        s.id: s
        for s in await session.scalars(
            select(ResearchSource).where(
                ResearchSource.id.in_(ids), ResearchSource.brand_id == brand_id
            )
        )
    }
    missing = [str(i) for i in ids if i not in found]
    if missing:
        raise ProblemError(422, "source_not_found", "unknown source for this brand", missing)
    sources = [found[i] for i in ids]
    cap = best_grade(sources)
    if GRADES.index(evidence_grade) < GRADES.index(cap):
        raise ProblemError(
            422,
            "grade_above_sources",
            "the evidence grade is stronger than the sources support",
            {"best_allowed": cap},
        )
    finding = ResearchFinding(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        topic=topic,
        summary=summary,
        relevance=relevance,
        evidence_grade=evidence_grade,
        status="active",
        data_realm=realm_of(sources),
        created_by_type="user" if ctx.actor_type == "user" else "agent",
        created_by_id=ctx.actor_id,
        proposed_by_execution_id=proposed_by_execution_id,
    )
    session.add(finding)
    await session.flush()
    cited: list[Cited] = []
    for ordinal, (citation, source) in enumerate(zip(citations, sources, strict=True), start=1):
        link = ResearchFindingSource(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            finding_id=finding.id,
            source_id=source.id,
            ordinal=ordinal,
            locator=citation.locator,
            quote=citation.quote,
        )
        session.add(link)
        cited.append(Cited(link, source))
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.finding_created",
        "research_finding",
        finding.id,
        {
            "brand_id": str(brand_id),
            "evidence_grade": evidence_grade,
            "sources": len(sources),
            "realm": finding.data_realm,
            "proposed_by_execution_id": (
                str(proposed_by_execution_id) if proposed_by_execution_id else None
            ),
        },
    )
    return finding, cited


async def archive_finding(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    finding_id: UUID,
    *,
    reason: str,
    now: datetime,
) -> ResearchFinding:
    finding = await session.get(ResearchFinding, finding_id, with_for_update=True)
    if finding is None or finding.brand_id != brand_id:
        raise not_found("finding")
    if finding.status == "archived":
        raise ProblemError(409, "already_archived", "the finding is already archived")
    finding.status = "archived"
    finding.archived_at = now
    finding.archived_by = ctx.user_id
    finding.archive_reason = reason
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.finding_archived",
        "research_finding",
        finding.id,
        {"brand_id": str(brand_id), "reason": reason},
    )
    return finding


async def citations(session: AsyncSession, finding_ids: Sequence[UUID]) -> dict[UUID, list[Cited]]:
    """Each finding's sources, in citation order."""
    result: dict[UUID, list[Cited]] = {i: [] for i in finding_ids}
    if not finding_ids:
        return result
    rows = await session.execute(
        select(ResearchFindingSource, ResearchSource)
        .join(ResearchSource, ResearchSource.id == ResearchFindingSource.source_id)
        .where(ResearchFindingSource.finding_id.in_(finding_ids))
        .order_by(ResearchFindingSource.finding_id, ResearchFindingSource.ordinal)
    )
    for link, source in rows:
        result[link.finding_id].append(Cited(link, source))
    return result


async def get_source(session: AsyncSession, brand_id: UUID, source_id: UUID) -> ResearchSource:
    source = await session.get(ResearchSource, source_id)
    if source is None or source.brand_id != brand_id:
        raise not_found("source")
    return source


async def active_findings(
    session: AsyncSession, brand_id: UUID, *, topic: str | None = None, limit: int = 20
) -> list[ResearchFinding]:
    """The brand's active findings, most relevant first; ``topic`` matches part of a topic,
    ignoring case."""
    query = select(ResearchFinding).where(
        ResearchFinding.brand_id == brand_id, ResearchFinding.status == "active"
    )
    if topic:
        query = query.where(ResearchFinding.topic.icontains(topic, autoescape=True))
    query = query.order_by(
        ResearchFinding.relevance.desc(), ResearchFinding.created_at.desc(), ResearchFinding.id
    )
    return list(await session.scalars(query.limit(limit)))
