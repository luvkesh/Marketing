"""Handlers for the read-only agent tool catalogue (``mos.agents.catalog.TOOLS``).

Every handler reads under the caller's tenant session, for the run's brand only, and answers
with labelled items (``mos.agents.context.render``) so tool results carry the same trust
labels as context. Arguments are Pydantic models: the runtime validates each call before a
handler runs. Nothing here writes.
"""

import json
from datetime import UTC, date, datetime
from typing import Any, Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mos.agent_context import builder
from mos.agents.context import ContextItem, render
from mos.agents.tools import AgentTool, Handler, ToolContext
from mos.brand.models import GUIDELINE_SECTIONS
from mos.core.errors import ProblemError
from mos.knowledge.embeddings import Embedder
from mos.knowledge.search import search
from mos.measurement import service as measurement
from mos.measurement.registry import registry as kpi_registry

MAX_SEARCH_RESULTS: Final = 10
MAX_EXPLAINED_OBSERVATIONS: Final = 50
NOTHING: Final = "Nothing found."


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


def _brand(tc: ToolContext) -> UUID:
    if tc.brand_id is None:
        raise ValueError("brand tools need a brand")
    return tc.brand_id


def _answer(items: list[ContextItem]) -> str:
    return render(items) if items else NOTHING


async def _facts(tc: ToolContext, args: FactArgs) -> str:
    items = await builder.confirmed_facts(tc.session, _brand(tc), _today())
    return _answer([i for i in items if args.key is None or i.title == args.key])


async def _guidelines(tc: ToolContext, args: GuidelineArgs) -> str:
    items = await builder.guidelines(tc.session, _brand(tc), _today())
    return _answer([i for i in items if args.section is None or i.title == args.section])


async def _claims(tc: ToolContext, args: NoArgs) -> str:
    return _answer(await builder.approved_claims(tc.session, _brand(tc), _today()))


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
    item = ContextItem(
        "performance_history",
        "confirmed",
        f"calculation {calc.id}",
        json.dumps(body, ensure_ascii=False),
        f"calculation:{calc.id}",
    )
    return render([item])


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


def _today() -> date:
    return datetime.now(UTC).date()


def catalogue(embedder: Embedder) -> dict[str, AgentTool]:
    """Every catalogue tool, by catalogue name, for ``runtime.run(tools=...)``."""
    return {
        "knowledge.search": AgentTool("knowledge.search", SearchArgs, _search(embedder)),
        "facts.read": AgentTool("facts.read", FactArgs, _facts),
        "guidelines.read": AgentTool("guidelines.read", GuidelineArgs, _guidelines),
        "claims.read": AgentTool("claims.read", NoArgs, _claims),
        "kpis.read": AgentTool("kpis.read", KpiArgs, _kpis),
        "measurement.explain": AgentTool("measurement.explain", ExplainArgs, _explain),
    }
