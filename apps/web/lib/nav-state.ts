/**
 * What the person last chose for the menu, kept in this browser as a small preferences
 * cookie (never localStorage or sessionStorage: tools/semgrep/mos.yaml
 * mos-web-no-browser-storage): which groups they opened or closed, and whether the sidebar
 * is narrowed to icons (lib/preferences.ts adds the theme the same way). Only display choices
 * are stored, nothing about the person or their data.
 * Read through `useSyncExternalStore`. The server renders from the same cookies
 * (`navCookies` in lib/preferences-server.ts), so the menu is drawn as the person left it from
 * the first paint and does not change under their pointer when the page hydrates.
 */
import type { NavGroupId } from "./nav";

export const GROUPS_KEY = "mos.nav.groups";
export const COMPACT_KEY = "mos.nav.compact";
const EVENT = "mos-nav-state";

/** A group the person opened (true) or closed (false); absent means the default. */
export type GroupChoices = Partial<Record<NavGroupId, boolean>>;

export function subscribe(onChange: () => void): () => void {
  window.addEventListener(EVENT, onChange);
  return () => window.removeEventListener(EVENT, onChange);
}

/** A year: the menu remembers the person's choices across visits. */
const MAX_AGE = 60 * 60 * 24 * 365;

/** The value of one cookie in a `document.cookie` string, decoded; "" when absent. */
export function cookieValue(cookies: string, key: string): string {
  for (const part of cookies.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === key) {
      try {
        return decodeURIComponent(rest.join("="));
      } catch {
        return "";
      }
    }
  }
  return "";
}

function read(key: string): string {
  return cookieValue(document.cookie, key);
}

/** Store one preference cookie (null removes it) and tell the subscribers. */
export function writeCookie(key: string, value: string | null): void {
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  document.cookie =
    value === null
      ? `${key}=; Path=/; Max-Age=0; SameSite=Lax${secure}`
      : `${key}=${encodeURIComponent(value)}; Path=/; Max-Age=${MAX_AGE}; SameSite=Lax${secure}`;
  window.dispatchEvent(new Event(EVENT));
}

/** The raw stored choices: a stable string, as `useSyncExternalStore` needs. */
export const groupsSnapshot = (): string => read(GROUPS_KEY);
export const compactSnapshot = (): string => read(COMPACT_KEY);

/** The menu cookies as the server read them, for the first render (raw cookie values). */
export interface SavedNav {
  groups: string;
  compact: string;
}

export function parseChoices(raw: string): GroupChoices {
  if (!raw) return {};
  try {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object" || Array.isArray(value)) return {};
    return Object.fromEntries(
      Object.entries(value).filter((entry): entry is [NavGroupId, boolean] => typeof entry[1] === "boolean"),
    ) as GroupChoices;
  } catch {
    return {};
  }
}

/**
 * Whether a group shows its pages: as the person last chose, else open when it holds
 * the page they are on.
 */
export function isOpen(choices: GroupChoices, group: NavGroupId, current: NavGroupId | undefined): boolean {
  return choices[group] ?? group === current;
}

export function choose(group: NavGroupId, open: boolean): void {
  const choices = parseChoices(groupsSnapshot());
  writeCookie(GROUPS_KEY, JSON.stringify({ ...choices, [group]: open }));
}

/** Arriving at a page inside a group the person had closed opens that group again. */
export function forget(group: NavGroupId): void {
  const choices = parseChoices(groupsSnapshot());
  if (choices[group] !== false) return;
  delete choices[group];
  writeCookie(GROUPS_KEY, JSON.stringify(choices));
}

export function setCompact(compact: boolean): void {
  writeCookie(COMPACT_KEY, compact ? "1" : null);
}
