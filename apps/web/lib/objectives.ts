import type { Schemas } from "@mos/api-client";

import { formatMetric } from "./metrics";

export type Category = Schemas["ObjectiveIn"]["category"];
export type ConstraintKind = Schemas["Constraint"]["kind"];

export const CATEGORIES: readonly Category[] = [
  "brand_awareness",
  "brand_perception",
  "engagement",
  "website_traffic",
  "lead_generation",
  "sales",
  "profitability",
  "retention",
  "product_launch",
  "market_expansion",
  "cac_reduction",
  "search_visibility",
  "other",
];

export const CONSTRAINT_KINDS: readonly ConstraintKind[] = [
  "budget",
  "brand",
  "legal",
  "channel",
  "market",
  "inventory",
  "timing",
  "other",
];

export const OBJECTIVE_STATUSES = ["active", "paused", "achieved", "archived"] as const;
export const OBJECTIVE_STATUS_HINT: Record<(typeof OBJECTIVE_STATUSES)[number], string> = {
  active: "Active: the AI plans for it",
  paused: "Paused: kept, but not planned for",
  achieved: "Achieved",
  archived: "Archived: no longer used",
};

export function oneOf<T extends string>(value: string, allowed: readonly T[], fallback: T): T {
  return (allowed as readonly string[]).includes(value) ? (value as T) : fallback;
}

/** Keys whose plain name is more than the key with spaces. */
const HUMAN: Record<string, string> = {
  cac_reduction: "Lower cost per new customer",
  lead_generation: "More enquiries",
  retention: "Keep customers coming back",
  search_visibility: "Show up in search",
};

export const human = (s: string): string =>
  HUMAN[s] ?? s.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

/**
 * A target, starting point or floor as people read it: "2.5%", "₹1,200", "40". Stored
 * numbers come back padded ("2.500000"); the padding is dropped, nothing is rounded.
 */
export function targetValue(value: string, unit: string | undefined, currency: string | null | undefined): string {
  const trimmed = /^-?\d+\.\d+$/.test(value) ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
  return formatMetric(trimmed, unit ?? "count", currency ?? null);
}

/** KPIs in name order, for a list people pick from (the registry lists them by key). */
export function byName<T extends { name: string }>(kpis: readonly T[]): T[] {
  return [...kpis].sort((a, b) => a.name.localeCompare(b.name, "en"));
}

/** A goal's default dates: a year from today, so a goal added in December is not already over. */
/** How far from today a goal's dates may reach either way (the API's GOAL_YEARS). */
export const GOAL_YEARS = 10;

/** The first and last day a goal's date inputs offer: within GOAL_YEARS years of today. */
export function goalDateBounds(today: string): { min: string; max: string } {
  const year = Number(today.slice(0, 4));
  return { min: `${year - GOAL_YEARS}-01-01`, max: `${year + GOAL_YEARS}-12-31` };
}

export function defaultTimeframe(today: string): { start: string; end: string } {
  const d = new Date(`${today}T00:00:00Z`);
  const end = new Date(Date.UTC(d.getUTCFullYear() + 1, d.getUTCMonth(), d.getUTCDate() - 1));
  return { start: today, end: end.toISOString().slice(0, 10) };
}

/**
 * The numbers that usually prove a kind of goal, offered first in its "Number to track"
 * picker. Every other number stays choosable below them.
 */
export const SUGGESTED_KPIS: Record<Category, readonly string[]> = {
  brand_awareness: ["unique_reach", "impressions", "share_of_voice", "branded_search_impressions"],
  brand_perception: ["net_sentiment", "review_rating", "nps", "csat"],
  engagement: ["er_impressions", "er_reach", "ctr"],
  website_traffic: ["sessions", "organic_sessions", "engaged_sessions"],
  lead_generation: ["qualified_leads", "cpl", "cpql"],
  sales: ["first_party_revenue", "conversion_rate", "landing_key_events", "roas"],
  profitability: ["contribution_after_ad_spend", "contribution_margin", "marketing_roi", "mer"],
  retention: ["repeat_purchase_rate", "churn_rate"],
  product_launch: ["unique_reach", "sessions", "first_party_revenue"],
  market_expansion: ["unique_reach", "sessions", "qualified_leads", "first_party_revenue"],
  cac_reduction: ["cac", "cpa", "payback_days"],
  search_visibility: ["gsc_clicks_non_brand", "avg_search_position", "branded_search_impressions"],
  other: [],
};

/** Numbers about how the team's own work runs: not something a business goal is about. */
export const NOT_FOR_GOALS: ReadonlySet<string> = new Set([
  "qa_first_pass_rate",
  "cost_per_approved_asset",
  "ai_cost",
  "publishing_success_rate",
]);

/**
 * The numbers a goal's picker offers: the operator numbers left out, except one the goal
 * already tracks (so it still shows by name).
 */
export function goalKpis<T extends { key: string }>(kpis: readonly T[], tracked: readonly string[] = []): T[] {
  return kpis.filter((k) => !NOT_FOR_GOALS.has(k.key) || tracked.includes(k.key));
}

/** Whether a goal's last day is before today (YYYY-MM-DD strings compare as dates). */
export function goalEnded(timeframeEnd: string, today: string): boolean {
  return timeframeEnd < today;
}
