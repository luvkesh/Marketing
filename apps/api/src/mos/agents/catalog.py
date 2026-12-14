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
    }
)

# Read-only tools for llm_tool_loop agents (implemented with that template, backlog 2.3.3).
TOOLS: Final[dict[str, str]] = {
    "knowledge.search": "Search the brand's confirmed and proposed knowledge",
    "facts.read": "Read confirmed business facts",
    "guidelines.read": "Read the brand's confirmed guidelines",
    "claims.read": "Read approved claims with their evidence",
    "kpis.read": "Read KPI definitions from the registry",
    "measurement.explain": "Explain a stored KPI calculation down to its raw data",
}
