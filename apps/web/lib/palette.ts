/**
 * The ⌘K command palette (backlog 1.3.3): pages to go to, and a brand's records found by
 * name through the search API. Pure helpers, shared by the route handler and the palette.
 */
import type { components } from "@mos/api-client";

import { fill, type Values } from "./i18n";
import type { MessageKey } from "./i18n/en";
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

const KINDS: readonly HitKind[] = [
  "product",
  "market",
  "competitor",
  "audience",
  "objective",
  "claim",
  "document",
  "fact",
];

/** The palette's words in the person's language (strings only: they cross to the browser). */
export interface PaletteLabels {
  placeholder: string;
  input: string;
  dialog: string;
  results: string;
  page: string;
  kinds: Record<HitKind, string>;
  /** "{n}" is MIN_QUERY. */
  min: string;
  searching: string;
  failed: string;
  idle: string;
  /** "{q}" is what was typed, "{n}" the count. */
  none: string;
  /** No records, but pages above do match: never "No records match" under a matching page. */
  pagesOnly: string;
  one: string;
  many: string;
}

export function paletteLabels(t: (key: MessageKey, values?: Values) => string): PaletteLabels {
  return {
    placeholder: t("palette.placeholder"),
    input: t("palette.input"),
    dialog: t("palette.dialog"),
    results: t("palette.results"),
    page: t("palette.page"),
    kinds: Object.fromEntries(KINDS.map((k) => [k, t(`palette.kind.${k}`)])) as Record<HitKind, string>,
    min: t("palette.min", { n: MIN_QUERY }),
    searching: t("palette.searching"),
    failed: t("palette.failed"),
    idle: t("palette.idle"),
    none: t("palette.none"),
    pagesOnly: t("palette.pagesOnly"),
    one: t("palette.one"),
    many: t("palette.many"),
  };
}

/** The page that lists each kind of record, under the brand's base path. */
const PAGE: Record<HitKind, string> = {
  product: "catalog",
  market: "languages",
  competitor: "competitors",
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
 * contains every word typed; all of them, in navigation order, when empty. Pages named
 * by their label come before pages found only by another name, and among them a label
 * that is exactly what was typed comes first, then labels that start with it, then the
 * rest in navigation order (so Enter on "team" opens Team, not AI team).
 */
export function matchPages(items: readonly NavItem[], query: string): NavItem[] {
  const typed = query.trim().toLowerCase().replace(/\s+/g, " ");
  const words = typed.split(" ").filter(Boolean);
  const has = (text: string) => words.every((w) => text.toLowerCase().includes(w));
  const rank = (label: string) => {
    const l = label.toLowerCase();
    return l === typed ? 0 : l.startsWith(typed) ? 1 : 2;
  };
  const byLabel = items
    .map((item, index) => ({ item, index }))
    .filter(({ item }) => has(item.label))
    .sort((a, b) => rank(a.item.label) - rank(b.item.label) || a.index - b.index)
    .map(({ item }) => item);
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

/** "No records match “goa”.", "1 record matches “goa”.", "3 records match “goa”." */
export function matchCount(
  labels: Pick<PaletteLabels, "none" | "pagesOnly" | "one" | "many">,
  count: number,
  q: string,
  pages = 0,
): string {
  const template = count === 0 ? (pages > 0 ? labels.pagesOnly : labels.none) : count === 1 ? labels.one : labels.many;
  return fill(template, { n: count, q });
}
