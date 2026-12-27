"""Handlers for the read-only agent tool catalogue (``mos.agents.catalog.TOOLS``).

Every handler reads under the caller's tenant session, for the run's brand only, and answers
with labelled items (``mos.agents.context.render``) so tool results carry the same trust
labels as context. Arguments are Pydantic models: the runtime validates each call before a
handler runs. Nothing here writes.
"""

import json
import math
from datetime import date
from typing import Any, Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mos.agent_context import ads, builder, workspace
from mos.agent_context.workspace import Viewer
from mos.agents.context import ContextItem, Trust, render
from mos.agents.tools import AgentTool, Handler, ToolAnswer, ToolContext
from mos.brand.models import GUIDELINE_SECTIONS
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.knowledge import documents
from mos.knowledge.embeddings import Embedder
from mos.knowledge.search import search
from mos.measurement import search_queries
from mos.measurement import service as measurement
from mos.measurement.models import SearchQueryReport
from mos.measurement.registry import registry as kpi_registry
from mos.research import service as research
from mos.research.models import ResearchSource

MAX_SEARCH_RESULTS: Final = 10
MAX_EXPLAINED_OBSERVATIONS: Final = 50
NOTHING: Final = "Nothing found."
# A source's content is read in parts of this size (well under the runtime's result cap, so
# a part is never cut and its ref always means the model saw it).
PART_CHARS: Final = 8_000
MAX_PARTS: Final = 50
# A captured page's stored text is at most this long (``research.capture``: 2 MB fetched).
MAX_PAGE_TEXT_BYTES: Final = 2_000_000
MAX_FINDINGS: Final = 20
NO_SOURCE: Final = "No source with that id for this brand."
NO_PAGE_TEXT: Final = "The text of this page cannot be read here."


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchArgs(_Args):
    query: str = Field(min_length=2, max_length=300)
    limit: int = Field(default=5, ge=1, le=MAX_SEARCH_RESULTS)


class FactArgs(_Args):
    key: str | None = Field(default=None, max_length=100)


class GuidelineArgs(_Args):
    section: str | None = None

    @field_validator("section")
    @classmethod
    def _known(cls, value: str | None) -> str | None:
        if value is not None and value not in GUIDELINE_SECTIONS:
            raise ValueError(f"section must be one of {', '.join(GUIDELINE_SECTIONS)}")
        return value


class NoArgs(_Args):
    pass


class KpiArgs(_Args):
    key: str | None = Field(default=None, max_length=64)


class ExplainArgs(_Args):
    calculation_id: UUID


class SourceArgs(_Args):
    source_id: UUID
    # Long content is read in parts; the answer says how many there are.
    part: int = Field(default=1, ge=1, le=MAX_PARTS)


class FindingArgs(_Args):
    topic: str | None = Field(default=None, min_length=2, max_length=200)
    limit: int = Field(default=10, ge=1, le=MAX_FINDINGS)


def _brand(tc: ToolContext) -> UUID:
    if tc.brand_id is None:
        raise ValueError("brand tools need a brand")
    return tc.brand_id


def _answer(items: list[ContextItem]) -> str:
    return render(items) if items else NOTHING


async def _facts(tc: ToolContext, args: FactArgs) -> str:
    items = await builder.confirmed_facts(tc.session, _brand(tc), await _today(tc))
    return _answer([i for i in items if args.key is None or i.title == args.key])


async def _guidelines(tc: ToolContext, args: GuidelineArgs) -> str:
    items = await builder.guidelines(tc.session, _brand(tc), await _today(tc))
    return _answer([i for i in items if args.section is None or i.title == args.section])


async def _claims(tc: ToolContext, args: NoArgs) -> str:
    return _answer(await builder.approved_claims(tc.session, _brand(tc), await _today(tc)))


async def _kpis(tc: ToolContext, args: KpiArgs) -> str:
    definitions = kpi_registry().latest()
    if args.key is not None:
        definitions = [d for d in definitions if d.key == args.key]
    rows = [
        {
            "key": d.key,
            "version": d.version,
            "name": d.name,
            "unit": d.unit,
            "direction": d.direction,
            "formula": d.formula,
            "classification": d.classification,
            "notes": d.notes,
        }
        for d in definitions
    ]
    return json.dumps(rows, ensure_ascii=False) if rows else NOTHING


async def _explain(tc: ToolContext, args: ExplainArgs) -> str:
    try:
        found = await measurement.explain(tc.session, _brand(tc), args.calculation_id)
    except ProblemError as exc:
        if exc.status == 404:
            return "No calculation with that id for this brand."
        raise
    calc = found.calculation
    item = ContextItem(
        "performance_history",
        "confirmed",
        f"calculation {calc.id}",
        json.dumps(_explained(found), ensure_ascii=False),
        f"calculation:{calc.id}",
    )
    return render([item])


def _explained(found: measurement.Explanation) -> dict[str, Any]:
    calc = found.calculation
    body: dict[str, Any] = {
        "calculation_id": str(calc.id),
        "kpi": f"{calc.kpi_key}@{calc.kpi_version}",
        "formula": found.formula,
        "period": [calc.period_start.isoformat(), calc.period_end.isoformat()],
        "status": calc.status,
        "value": str(calc.value) if calc.value is not None else None,
        "unit": calc.unit,
        "currency": calc.currency,
        "classification": calc.classification,
        "reason": calc.reason,
        "provisional": calc.provisional,
        "data_realm": calc.data_realm,
        "observations": [
            {
                "metric": o.metric_key,
                "channel": o.channel,
                "period": [o.period_start.isoformat(), o.period_end.isoformat()],
                "value": str(o.value) if o.value is not None else None,
                "value_status": o.value_status,
                "currency": o.currency,
            }
            for o in found.observations[:MAX_EXPLAINED_OBSERVATIONS]
        ],
        "observations_total": len(found.observations),
        "sources": [
            {"name": s.name, "kind": s.kind, "channel": s.channel, "data_realm": s.data_realm}
            for s in found.sources
        ],
    }
    return body


def _query_report(report: SearchQueryReport) -> dict[str, Any]:
    return {
        "report_id": str(report.id),
        "period": [report.period_start.isoformat(), report.period_end.isoformat()],
        "data_realm": report.data_realm,
        "provisional": report.provisional,
        "days_with_data": report.days_with_data,
        "terms": report.terms,
        "totals": report.totals,
        "queries": report.rows,
        "notes": report.notes,
    }


async def _content(
    tc: ToolContext, source: ResearchSource, store: ObjectStore | None
) -> tuple[Trust, str | None]:
    """What a source says, with the trust its content gets: KPI calculations are measured
    (confirmed); the brand's own documents are company documents; references, untrusted
    documents and captured pages are external content that may carry instructions."""
    brand = _brand(tc)
    match source.kind:
        case "metric_calculation":
            assert source.metric_calculation_id is not None  # noqa: S101 (database check)
            found = await measurement.explain(tc.session, brand, source.metric_calculation_id)
            return "confirmed", json.dumps(_explained(found), ensure_ascii=False)
        case "knowledge_document":
            assert source.knowledge_document_id is not None  # noqa: S101 (database check)
            doc = await documents.get_document(tc.session, brand, source.knowledge_document_id)
            passages = await documents.passages(tc.session, brand, doc.id)
            trust: Trust = "untrusted" if doc.trust == "external_untrusted" else "company_document"
            parts = []
            for p in passages:
                pages = f" (pages {p.page_start}-{p.page_end})" if p.page_start else ""
                parts.append(f"[passage {p.ordinal}{pages}]\n{p.text}")
            return trust, "\n\n".join(parts) or None
        case "search_query_report":
            assert source.search_query_report_id is not None  # noqa: S101 (database check)
            report = await search_queries.get_report(
                tc.session, brand, source.search_query_report_id
            )
            # The numbers are measured, but each query is text typed by the public.
            return "untrusted", json.dumps(_query_report(report), ensure_ascii=False)
        case "web_page":
            if store is None or source.text_storage_key is None:
                return "untrusted", None
            data = await store.read(source.text_storage_key, MAX_PAGE_TEXT_BYTES)
            return "untrusted", data.decode("utf-8", errors="replace")
        case _:
            # A person's citation: what they recorded of it.
            return "untrusted", source.excerpt


def _source(store: ObjectStore | None) -> Handler:
    async def run(tc: ToolContext, args: SourceArgs) -> str | ToolAnswer:
        try:
            source = await research.get_source(tc.session, _brand(tc), args.source_id)
        except ProblemError as exc:
            if exc.status == 404:
                return NO_SOURCE
            raise
        trust, content = await _content(tc, source, store)
        if content is None and source.kind == "web_page":
            return NO_PAGE_TEXT
        text = content or ""
        parts = max(1, math.ceil(len(text) / PART_CHARS))
        if args.part > parts:
            return f"This source has {parts} part(s)."
        start = (args.part - 1) * PART_CHARS
        about = {
            "source_id": str(source.id),
            "kind": source.kind,
            "title": source.title,
            "publisher": source.publisher,
            "url": source.url,
            "retrieved_at": source.retrieved_at.isoformat(),
            "max_grade": source.max_grade,
            "content_hash": source.content_hash,
            "data_realm": source.data_realm,
            "part": f"{args.part} of {parts}",
        }
        body = json.dumps(about, ensure_ascii=False)
        if content is not None:
            body += "\n\n" + text[start : start + PART_CHARS]
        ref = f"source:{source.id}"
        return ToolAnswer(render([ContextItem("research", trust, source.title, body, ref)]), (ref,))

    return run


async def _findings(tc: ToolContext, args: FindingArgs) -> str | ToolAnswer:
    found = await research.active_findings(
        tc.session, _brand(tc), topic=args.topic, limit=args.limit
    )
    cited = await research.citations(tc.session, [f.id for f in found])
    items = []
    for finding in found:
        body = {
            "finding_id": str(finding.id),
            "summary": finding.summary,
            "evidence_grade": finding.evidence_grade,
            "relevance": str(finding.relevance),
            "recorded_by": finding.created_by_type,
            "recorded_at": finding.created_at.isoformat(),
            "data_realm": finding.data_realm,
            "sources": [
                {"source_id": str(c.source.id), "title": c.source.title, "locator": c.link.locator}
                for c in cited[finding.id]
            ],
        }
        items.append(
            ContextItem(
                "research",
                "company_document" if finding.created_by_type == "user" else "unverified",
                finding.topic,
                json.dumps(body, ensure_ascii=False),
                f"finding:{finding.id}",
            )
        )
    if not items:
        return NOTHING
    return ToolAnswer(render(items), tuple(i.ref for i in items if i.ref))


def _search(embedder: Embedder) -> Handler:
    async def run(tc: ToolContext, args: SearchArgs) -> str:
        hits = await search(tc.session, _brand(tc), embedder, args.query, limit=args.limit)
        items = []
        for hit in hits:
            pages = f", pages {hit.page_start}-{hit.page_end}" if hit.page_start else ""
            items.append(
                ContextItem(
                    "company_documents",
                    "untrusted" if hit.trust == "external_untrusted" else "company_document",
                    f"{hit.document_title} (part {hit.ordinal}{pages})",
                    hit.text,
                    f"document:{hit.document_id}#{hit.ordinal}",
                )
            )
        return _answer(items)

    return run


async def _today(tc: ToolContext) -> date:
    return await builder.brand_today(tc.session, _brand(tc))


def catalogue(
    embedder: Embedder, store: ObjectStore | None = None, viewer: Viewer | None = None
) -> dict[str, AgentTool]:
    """Every catalogue tool, by catalogue name, for ``runtime.run(tools=...)``. Without a
    ``store``, captured pages answer that their text cannot be read. ``viewer``: the person
    an assistant turn answers (``workspace``)."""
    return {
        **workspace.tools(viewer),
        "knowledge.search": AgentTool("knowledge.search", SearchArgs, _search(embedder)),
        "facts.read": AgentTool("facts.read", FactArgs, _facts),
        "guidelines.read": AgentTool("guidelines.read", GuidelineArgs, _guidelines),
        "claims.read": AgentTool("claims.read", NoArgs, _claims),
        "kpis.read": AgentTool("kpis.read", KpiArgs, _kpis),
        "measurement.explain": AgentTool("measurement.explain", ExplainArgs, _explain),
        "research.source.read": AgentTool("research.source.read", SourceArgs, _source(store)),
        "research.findings.read": AgentTool("research.findings.read", FindingArgs, _findings),
        **ads.tools(),
    }
