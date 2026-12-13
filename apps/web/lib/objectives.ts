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

export const human = (s: string): string =>
  s.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
