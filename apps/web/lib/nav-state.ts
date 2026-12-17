/**
 * What the person last chose for the menu, kept in this browser (localStorage): which
 * groups they opened or closed, and whether the sidebar is narrowed to icons. Read
 * through `useSyncExternalStore`, so the server renders the defaults and the browser
 * catches up after hydration without a mismatch.
 */
import type { NavGroupId } from "./nav";

const GROUPS_KEY = "mos.nav.groups";
const COMPACT_KEY = "mos.nav.compact";
const EVENT = "mos-nav-state";

/** A group the person opened (true) or closed (false); absent means the default. */
export type GroupChoices = Partial<Record<NavGroupId, boolean>>;

export function subscribe(onChange: () => void): () => void {
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

function read(key: string): string {
  try {
    return window.localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function write(key: string, value: string | null): void {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    // Storage may be full or blocked; the menu still works, it just won't remember.
  }
  window.dispatchEvent(new Event(EVENT));
}

/** The raw stored choices: a stable string, as `useSyncExternalStore` needs. */
export const groupsSnapshot = (): string => read(GROUPS_KEY);
export const compactSnapshot = (): string => read(COMPACT_KEY);
export const serverSnapshot = (): string => "";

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
  write(GROUPS_KEY, JSON.stringify({ ...choices, [group]: open }));
}

/** Arriving at a page inside a group the person had closed opens that group again. */
export function forget(group: NavGroupId): void {
  const choices = parseChoices(groupsSnapshot());
  if (choices[group] !== false) return;
  delete choices[group];
  write(GROUPS_KEY, JSON.stringify(choices));
}

export function setCompact(compact: boolean): void {
  write(COMPACT_KEY, compact ? "1" : null);
}
