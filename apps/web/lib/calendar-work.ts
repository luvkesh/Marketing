/**
 * What a calendar entry's page shows of the work for it: the versions of
 * its brief, main version and channel versions that still count.
 */

/** For each group (a brief, the main version, one channel and format), the versions that are
 * not replaced, newest first; a group whose versions were all replaced shows its newest. */
export function latestVersions<T extends { version: number; status: string }>(rows: readonly T[], group: (row: T) => string): T[] {
  const groups = new Map<string, T[]>();
  for (const r of rows) {
    const key = group(r);
    groups.set(key, [...(groups.get(key) ?? []), r]);
  }
  const out: T[] = [];
  for (const list of groups.values()) {
    const sorted = [...list].sort((a, b) => b.version - a.version);
    const open = sorted.filter((r) => r.status !== "superseded");
    out.push(...(open.length > 0 ? open : sorted.slice(0, 1)));
  }
  return out;
}

/** A publication counts for an entry's page unless it was cancelled or deleted. */
export const livePost = (p: { status: string }): boolean => p.status !== "cancelled" && p.status !== "deleted";

/** A main theme of an approved strategy, with the days that strategy covers. */
export interface ThemeOption {
  id: string;
  label: string;
  start: string;
  end: string;
}

/**
 * The themes an entry on `day` can take: those of the approved strategies covering the day
 * (the API refuses any other, "That theme is not in an approved strategy covering this day"),
 * once each, plus the entry's current theme so an edit keeps it. With no day chosen yet, every
 * theme, once each.
 */
export function themesFor(options: readonly ThemeOption[], day: string, current?: string | null): { id: string; label: string }[] {
  const out = new Map<string, string>();
  for (const o of options) {
    if (day && (day < o.start || day > o.end) && o.id !== current) continue;
    if (!out.has(o.id)) out.set(o.id, o.label);
  }
  return [...out].map(([id, label]) => ({ id, label }));
}
