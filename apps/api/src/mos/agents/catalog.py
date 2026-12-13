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
}
TOOL_SCOPES: Final[dict[str, str | None]] = {
    "knowledge.search": "company_documents",
    "facts.read": "confirmed_knowledge",
    "guidelines.read": "brand_guidelines",
    "claims.read": "approved_claims",
    "kpis.read": None,
    "measurement.explain": "performance_history",
}
