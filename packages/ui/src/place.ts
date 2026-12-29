"use client";

import { useCallback, useSyncExternalStore } from "react";

/**
 * The person's place on a page, kept in the address after `#` so a Refresh (or a link sent to
 * a colleague) opens the page as it was left (owner, 2026-12-29: "every page has its own URL;
 * every action and type selection should also have a # ref").
 *
 * The page itself and the views the server draws (filters, periods, page numbers) stay in the
 * path and the `?query`. What changes only in the browser goes after `#` as `key=value` pairs,
 * joined by `&`, after a plain item anchor when there is one:
 *
 *   /o/…/b/…/workforce/writer#tab=runs
 *   /o/…/b/…/calendar#entry-42&open=more-options
 *   /o/…/b/…/ads/new#objective=leads&open=more-options,edit-2
 *
 * Keys the library writes: `tab` (Tabs), `open` (Disclosure panels, a comma list), `sheet`
 * (a side panel or dialog with a `place`), and a choice's own field name (Segmented,
 * OptionTiles, a select). Words a person types never go in the address: they could be private,
 * and an address is kept in the browser's history and shared in links.
 *
 * Writes use `history.replaceState`, so a choice does not add a step to Back, and the page
 * does not scroll or reload.
 */

export type Place = {
  /** The plain `#id` an item link points at, when there is one. */
  anchor: string;
  values: Map<string, string>;
};

const EVENT = "mos-place";

function decode(s: string): string {
  try {
    return decodeURIComponent(s.replace(/\+/g, " "));
  } catch {
    return s;
  }
}

/** The place an address's `#fragment` holds. */
export function parsePlace(hash: string): Place {
  const values = new Map<string, string>();
  let anchor = "";
  for (const part of hash.replace(/^#/, "").split("&")) {
    if (!part) continue;
    const at = part.indexOf("=");
    if (at < 0) {
      if (!anchor) anchor = decode(part);
      continue;
    }
    const key = decode(part.slice(0, at));
    if (key) values.set(key, decode(part.slice(at + 1)));
  }
  return { anchor, values };
}

// Readable in the address: only what would break it is escaped.
const enc = (s: string) => encodeURIComponent(s).replace(/%2C/gi, ",").replace(/%3A/gi, ":").replace(/%2F/gi, "/");

/** The `#fragment` for a place ("" when there is nothing to keep). */
export function formatPlace({ anchor, values }: Place): string {
  const parts: string[] = [];
  if (anchor) parts.push(enc(anchor));
  for (const [k, v] of values) if (v !== "") parts.push(`${enc(k)}=${enc(v)}`);
  return parts.length ? `#${parts.join("&")}` : "";
}

/** The place in this page's address now. */
export function readPlace(): Place {
  return parsePlace(typeof window === "undefined" ? "" : window.location.hash);
}

/** One value of the place ("" when absent). */
export function placeValue(key: string): string {
  return readPlace().values.get(key) ?? "";
}

/** Sets one value (null or "" removes it) in the address, without a step in history or a scroll. */
export function writePlace(key: string, value: string | null): void {
  if (typeof window === "undefined") return;
  const place = readPlace();
  if ((place.values.get(key) ?? "") === (value ?? "")) return;
  if (value) place.values.set(key, value);
  else place.values.delete(key);
  const { pathname, search } = window.location;
  // Next.js folds a native replaceState into its router (docs: linking-and-navigating).
  window.history.replaceState(null, "", `${pathname}${search}${formatPlace(place)}`);
  window.dispatchEvent(new Event(EVENT));
}

/** The items of a comma list value (`open=a,b`). */
export function placeList(key: string): string[] {
  return placeValue(key)
    .split(",")
    .filter(Boolean);
}

/** Adds or takes one item out of a comma list value. */
export function togglePlaceItem(key: string, item: string, on: boolean): void {
  const items = placeList(key).filter((i) => i !== item);
  if (on) items.push(item);
  writePlace(key, items.join(",") || null);
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(EVENT, onChange);
  window.addEventListener("hashchange", onChange);
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("hashchange", onChange);
  };
}

/**
 * One value of the place, kept in step with the address: "" on the server and in the first
 * paint (the server never sees `#`), the address's value right after.
 */
export function usePlace(key: string): [string, (value: string | null) => void] {
  const value = useSyncExternalStore(
    subscribe,
    () => placeValue(key),
    () => "",
  );
  const set = useCallback((next: string | null) => writePlace(key, next), [key]);
  return [value, set];
}

/** A short, address-friendly name made from a label ("More options…" → "more-options"). */
export function placeSlug(label: string): string {
  return (
    label
      .toLowerCase()
      .replace(/[^\p{L}\p{M}\p{N}]+/gu, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 40) || "panel"
  );
}
