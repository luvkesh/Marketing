"""KPI keys available to targets in Phase 1.

This is the v1 subset of docs/KPI_REGISTRY.md. Phase 2 (backlog 2.6.3) replaces it with
the versioned registry loaded from ``packages/schemas/kpis``; keys stay the same.
"""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class KpiSpec:
    key: str
    name: str
    unit: Literal["percent", "count", "currency", "ratio", "score", "days", "position"]
    direction: Literal["higher_is_better", "lower_is_better"]


_SPECS = [
    KpiSpec("unique_reach", "Unique reach (per platform)", "count", "higher_is_better"),
    KpiSpec("impressions", "Impressions", "count", "higher_is_better"),
    KpiSpec(
        "branded_search_impressions", "Branded search impressions", "count", "higher_is_better"
    ),
    KpiSpec("share_of_voice", "Share of voice", "percent", "higher_is_better"),
    KpiSpec("net_sentiment", "Net sentiment", "percent", "higher_is_better"),
    KpiSpec("review_rating", "Average review rating", "score", "higher_is_better"),
    KpiSpec("er_reach", "Engagement rate by reach", "percent", "higher_is_better"),
    KpiSpec("ctr", "Click-through rate", "percent", "higher_is_better"),
    KpiSpec("sessions", "Website sessions", "count", "higher_is_better"),
    KpiSpec("organic_sessions", "Organic sessions", "count", "higher_is_better"),
    KpiSpec("engaged_sessions", "Engaged sessions", "count", "higher_is_better"),
    KpiSpec("gsc_clicks_non_brand", "Non-brand organic search clicks", "count", "higher_is_better"),
    KpiSpec("avg_search_position", "Average search position", "position", "lower_is_better"),
    KpiSpec("qualified_leads", "Qualified leads", "count", "higher_is_better"),
    KpiSpec("cpl", "Cost per lead", "currency", "lower_is_better"),
    KpiSpec("cpql", "Cost per qualified lead", "currency", "lower_is_better"),
    KpiSpec("conversion_rate", "Conversion rate", "percent", "higher_is_better"),
    KpiSpec("first_party_revenue", "Revenue (first-party)", "currency", "higher_is_better"),
    KpiSpec("contribution_margin", "Contribution margin", "currency", "higher_is_better"),
    KpiSpec("roas", "Return on ad spend (attributed)", "ratio", "higher_is_better"),
    KpiSpec("mer", "Marketing efficiency ratio", "ratio", "higher_is_better"),
    KpiSpec("cac", "Customer acquisition cost", "currency", "lower_is_better"),
    KpiSpec("repeat_purchase_rate", "Repeat purchase rate", "percent", "higher_is_better"),
    KpiSpec("churn_rate", "Customer churn", "percent", "lower_is_better"),
    KpiSpec("nps", "Net Promoter Score", "score", "higher_is_better"),
    KpiSpec("csat", "Customer satisfaction", "score", "higher_is_better"),
    KpiSpec("payback_days", "CAC payback period", "days", "lower_is_better"),
]

KPIS: dict[str, KpiSpec] = {s.key: s for s in _SPECS}
