/**
 * The ⌘K command palette (backlog 1.3.3): pages to go to, and a brand's records found by
 * name through the search API. Pure helpers, shared by the route handler and the palette.
 */
import type { components } from "@mos/api-client";

import type { NavItem } from "./nav";

export type SearchHit = components["schemas"]["SearchHitOut"];
export type HitKind = SearchHit["kind"];

/** What the palette shows for one record, and where choosing it leads. */
export interface PaletteResult {
  kind: HitKind;
  id: string;
  title: string;
  detail: string | null;
  status: string | null;
  href: string;
}

export const MIN_QUERY = 2;

export const KIND_LABEL: Record<HitKind, string> = {
  product: "Product",
  market: "Market",
  competitor: "Competitor",
  audience: "Customer group",
  objective: "Goal",
  claim: "Approved statement",
  document: "Document",
  fact: "Fact",
};

/** The page that lists each kind of record, under the brand's base path. */
const PAGE: Record<HitKind, string> = {
  product: "catalog",
  market: "catalog",
  competitor: "catalog",
  audience: "audiences",
  objective: "objectives",
  claim: "claims",
  document: "knowledge",
  fact: "knowledge/facts",
};

export function hrefFor(base: string, kind: HitKind): string {
  return `${base}/${PAGE[kind]}`;
}

export function toResults(base: string, hits: readonly SearchHit[]): PaletteResult[] {
  return hits.map((h) => ({ ...h, href: hrefFor(base, h.kind) }));
}

/**
 * Pages whose label, or one of its other names (an earlier label, a platform's term),
 * contains every word typed, in navigation order; all of them when empty. Pages named
 * by their label come before pages found only by another name.
 */
export function matchPages(items: readonly NavItem[], query: string): NavItem[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const has = (text: string) => words.every((w) => text.toLowerCase().includes(w));
  const byLabel = items.filter((item) => has(item.label));
  const byAlias = items.filter((item) => !has(item.label) && (item.aliases ?? []).some(has));
  return [...byLabel, ...byAlias];
}

/** "⌘K" on Apple devices, "Ctrl K" elsewhere. */
export function shortcutLabel(platform: string): string {
  return /mac|iphone|ipad/i.test(platform) ? "⌘K" : "Ctrl K";
}

/** Moves the highlighted option with the arrow keys, wrapping at both ends. */
export function step(active: number, count: number, by: 1 | -1): number {
  if (count === 0) return -1;
  if (active < 0) return by === 1 ? 0 : count - 1;
  return (active + by + count) % count;
}

/** "No records match", "1 record matches", "3 records match". */
export function matchCount(count: number): string {
  if (count === 0) return "No records match";
  return count === 1 ? "1 record matches" : `${count} records match`;
}
