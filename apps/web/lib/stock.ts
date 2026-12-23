import type { components } from "@mos/api-client";

import type { ArtName } from "./art";

export type StockItem = components["schemas"]["StockItemOut"];
export type StockSource = components["schemas"]["StockSourceOut"];
export type StockSourceState = components["schemas"]["StockSourceStateOut"];
export type StockKind = StockItem["kind"];

export const STOCK_KINDS = ["photo", "video", "sound"] as const;

export const STOCK_KIND_LABEL: Record<StockKind, string> = {
  photo: "Photos",
  video: "Videos",
  sound: "Sounds",
};

export const STOCK_KIND_ART: Record<StockKind, ArtName> = {
  photo: "images",
  video: "clapperboard",
  sound: "bell",
};

/** The kind asked for, or photos. */
export function stockKind(value: string | undefined): StockKind {
  return (STOCK_KINDS as readonly string[]).includes(value ?? "") ? (value as StockKind) : "photo";
}

/** A page number from the address, 1 to 20. */
export function stockPage(value: string | undefined): number {
  const n = Number(value);
  return Number.isInteger(n) && n >= 1 && n <= 20 ? n : 1;
}

/** What to tell a person about a library that did not give results this time. */
export function sourceNote(state: StockSourceState): string | null {
  if (state.state === "busy") {
    const wait = state.retry_after_seconds;
    return `${state.label} is busy right now${wait ? `; try again in about ${Math.max(1, Math.round(wait / 60))} min` : ""}.`;
  }
  if (state.state === "unavailable") return `${state.label} did not answer. Try again soon.`;
  if (state.state === "refused") return `${state.label} did not accept our key. An admin needs to check it.`;
  return null;
}

/**
 * True when no library searched gave an answer (each was busy, did not answer or refused our
 * key): an empty result then says nothing about the words, so "Nothing found" would mislead.
 */
export function noLibraryAnswered(states: readonly StockSourceState[]): boolean {
  return states.length > 0 && states.every((s) => s.state !== "ok");
}

/** "0:42" for a length in milliseconds. */
export function clipLength(ms: number | null | undefined): string | null {
  if (ms == null || ms <= 0) return null;
  const seconds = Math.round(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

/** Libraries that have this kind, in their order. */
export function sourcesFor(sources: readonly StockSource[], kind: StockKind): StockSource[] {
  return sources.filter((s) => s.kinds.includes(kind));
}

/** Each result once: a library can list the same file twice on one page, also under two
 * ids (the same title, maker and size would read as the same picture twice). */
export function uniqueItems<T extends Pick<StockItem, "source" | "id"> & Partial<Pick<StockItem, "title" | "creator" | "width" | "height">>>(
  items: readonly T[],
): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    const keys = [`${item.source}:${item.id}`];
    if (item.title && item.creator) keys.push(`${item.source}|${item.title}|${item.creator}|${item.width ?? ""}x${item.height ?? ""}`);
    if (keys.some((k) => seen.has(k))) return false;
    for (const k of keys) seen.add(k);
    return true;
  });
}
