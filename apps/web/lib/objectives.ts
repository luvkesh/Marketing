import type { Schemas } from "@mos/api-client";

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
