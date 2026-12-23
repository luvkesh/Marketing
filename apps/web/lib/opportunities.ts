import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type Opportunity = Schemas["OpportunityOut"];
export type OpportunityScore = Schemas["OpportunityScoreOut"];
export type Factor = Schemas["FactorOut"];
export type FactorWeights = Schemas["OpportunityWeightsOut"];
export type Status = Opportunity["status"];

export const STATUS: Record<Status, { label: string; tone: Tone }> = {
  new: { label: "New", tone: "info" },
  accepted: { label: "Accepted", tone: "success" },
  rejected: { label: "Rejected", tone: "neutral" },
  planned: { label: "Planned", tone: "neutral" },
};

/** Where a person can move an opportunity (mirrors mos.opportunities.service.TRANSITIONS). */
export const MOVES: Record<Status, { to: Status; label: string }[]> = {
  new: [
    { to: "accepted", label: "Accept" },
    { to: "rejected", label: "Reject" },
  ],
  accepted: [
    { to: "planned", label: "Mark planned" },
    { to: "rejected", label: "Reject" },
  ],
  rejected: [{ to: "new", label: "Reopen" }],
  planned: [{ to: "accepted", label: "Back to accepted" }],
};

/** The list's tabs: open is new and accepted together. */
export const VIEWS = ["open", "planned", "rejected"] as const;
export type View = (typeof VIEWS)[number];
export const VIEW_LABEL: Record<View, string> = { open: "Open", planned: "Planned", rejected: "Rejected" };

export function view(value: string | undefined): View {
  return VIEWS.includes(value as View) ? (value as View) : "open";
}

/** Why a factor or a score is unavailable (mos.opportunities.scoring reasons). */
const REASON: Record<string, string> = {
  no_objective_linked: "Not linked to a goal.",
  objective_weights_not_set: "How much each goal matters is not saved yet: save the split on Goals.",
  not_rated: "Fit with your customers not rated.",
  no_active_finding: "No active research finding behind it.",
  no_search_demand_data: "Not measured yet, so it is left out of how much is known.",
  not_estimated: "Effort not estimated.",
  not_assessed: "Risk not assessed.",
  low_coverage: "Too little is known to score it: under half of what can be known is known.",
};

export function reasonText(reason: string | null | undefined): string {
  return (reason ? REASON[reason] : undefined) ?? "Not available.";
}

/** "72.6" from the API's decimal string, or null when there is no score. */
export function points(value: string | null | undefined): string | null {
  if (value === null || value === undefined || value === "") return null;
  return Number(value).toFixed(1);
}

/** A 0–1 decimal string as a whole or one-decimal percentage ("85%", "17.6%"). */
export function share(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "-";
  const pct = Math.round(Number(value) * 1000) / 10;
  return `${Number.isInteger(pct) ? pct.toFixed(0) : pct.toFixed(1)}%`;
}

export const RATINGS = ["audience_fit", "effort", "risk_level"] as const;
export type Rating = (typeof RATINGS)[number];

export const RATING_LABEL: Record<Rating, { label: string; low: string; high: string }> = {
  audience_fit: { label: "Fits your customers", low: "poor", high: "strong" },
  effort: { label: "Effort", low: "little", high: "a lot" },
  risk_level: { label: "Risk", low: "low", high: "high" },
};

/** A 1–5 rating from a select; "" means not assessed (the factor stays unavailable). */
export function rating(form: FormData, key: Rating): number | null {
  const raw = form.get(key);
  if (typeof raw !== "string" || raw === "") return null;
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 && n <= 5 ? n : null;
}

/** Ticked ids of one kind, once each, in the order they appear. */
export function ticked(form: FormData, key: string): string[] {
  return [...new Set(form.getAll(key).filter((v): v is string => typeof v === "string" && v !== ""))];
}

/** One risk per line; blank lines dropped. */
export function risksFrom(value: string): string[] {
  return value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/** Most risks an idea lists, and the longest one (the API's OpportunityIn.risks). */
export const MAX_RISKS = 10;
export const MAX_RISK_LENGTH = 300;

/** Why the risks typed cannot be saved, in plain words, or null when they can. */
export function risksProblem(risks: string[]): string | null {
  if (risks.length > MAX_RISKS) return `List at most ${MAX_RISKS} risks, one per line.`;
  const long = risks.findIndex((r) => r.length > MAX_RISK_LENGTH);
  if (long >= 0) return `Risk ${long + 1} is too long: keep each risk to ${MAX_RISK_LENGTH} characters.`;
  return null;
}

/** Factor weights from the allocator's fields (`w:<factor>`). */
export function weightsFrom(form: FormData): Record<string, number> {
  const raw: Record<string, number> = {};
  for (const [key, value] of form.entries()) {
    if (key.startsWith("w:")) raw[key.slice(2)] = Number(value);
  }
  return raw;
}

/**
 * How the known factors are scaled to make the whole score: only the factors with a value
 * count, so each counts for its weight over the weight of all the known ones. `counts` is
 * per factor (0 to 1), `known` the known factors' total weight (0 to 1).
 */
export function effectiveWeights(factors: readonly Pick<Factor, "factor" | "status" | "weight">[]): {
  known: number;
  counts: Record<string, number>;
} {
  const known = factors.filter((f) => f.status === "ok").reduce((sum, f) => sum + Number(f.weight), 0);
  const counts: Record<string, number> = {};
  for (const f of factors) if (f.status === "ok" && known > 0) counts[f.factor] = Number(f.weight) / known;
  return { known, counts };
}

/** The scoring rules' version people read ("version 2"), from the API's methodology. */
export function rulesVersion(methodology: string): string {
  const n = /@(\d+)$/.exec(methodology)?.[1];
  return n ? `version ${n} of the scoring rules` : "the scoring rules";
}
