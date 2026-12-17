"""What an agent definition may name: memory scopes (AGENT_ARCHITECTURE.md §5) and read-only
tools. Nothing here can write or reach an external system."""

from typing import Final

MEMORY_SCOPES: Final[frozenset[str]] = frozenset(
    {
        "confirmed_knowledge",
        "proposed_knowledge",
        "brand_guidelines",
        "approved_claims",
        "strategy_history",
        "audience_insights",
        "experiment_results",
        "performance_history",
        # Uploaded documents: company documents (not confirmed) and untrusted external ones.
        "company_documents",
        # Research sources (references, documents, KPI calculations, captured pages) and the
        # findings that cite them (mos.research).
        "research",
    }
)

# Read-only tools for llm_tool_loop agents (handlers in mos.agent_context.tools). Each tool
# reads one memory scope, which the agent must declare (None: not tenant data).
TOOLS: Final[dict[str, str]] = {
    "knowledge.search": "Search the brand's uploaded documents. Results are not confirmed.",
    "facts.read": "Read the brand's confirmed business facts, all or one key.",
    "guidelines.read": "Read the brand's confirmed guideline sections, all or one section.",
    "claims.read": "Read the brand's approved claims that are valid today.",
    "kpis.read": "Read KPI definitions (formula, unit, direction) from the registry.",
    "measurement.explain": "Explain a stored KPI calculation down to its observations and sources.",
    "research.source.read": (
        "Read one research source of the brand by id: what it is, when it was retrieved, the"
        " strongest grade it supports, and its content (long texts in parts)."
    ),
    "research.findings.read": "Read the brand's active research findings, optionally by topic.",
    "ads.campaigns.read": (
        "List the brand's paid campaigns: status, budget, days, the KPI that judges each."
    ),
    "ads.spend.read": (
        "Read what the platform reported one campaign spent, day by day (estimated or"
        " confirmed); a day not read is missing, not zero."
    ),
    "ads.kpi.read": (
        "Read one KPI of one campaign over its last complete days and as many days before,"
        " computed by measurement, with its classification."
    ),
    "ads.decisions.read": (
        "Read one campaign's decisions: what each expected and, once judged, what was observed."
    ),
    "budgets.read": (
        "Read the budgets that bind the brand and how much of each is used in today's window."
    ),
}
TOOL_SCOPES: Final[dict[str, str | None]] = {
    "knowledge.search": "company_documents",
    "facts.read": "confirmed_knowledge",
    "guidelines.read": "brand_guidelines",
    "claims.read": "approved_claims",
    "kpis.read": None,
    "measurement.explain": "performance_history",
    "research.source.read": "research",
    "research.findings.read": "research",
    "ads.campaigns.read": "performance_history",
    "ads.spend.read": "performance_history",
    "ads.kpi.read": "performance_history",
    "ads.decisions.read": "performance_history",
    "budgets.read": "performance_history",
}
