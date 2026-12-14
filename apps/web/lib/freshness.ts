import type { Tone } from "@mos/ui";

/** How current a data source's numbers are (API `SourceOut.freshness`). */
export type Freshness = "fresh" | "stale" | "never_synced" | "no_sla";

export type SourceFreshness = {
  name: string;
  freshness: string;
  freshness_sla_hours: number | null;
  last_synced_at: string | null;
  stale_since: string | null;
};

export const FRESHNESS_LABEL: Record<Freshness, string> = {
  fresh: "Fresh",
  stale: "Stale",
  never_synced: "Never synced",
  no_sla: "No freshness target",
};

export const FRESHNESS_TONE: Record<Freshness, Tone> = {
  fresh: "success",
  stale: "warning",
  never_synced: "warning",
  no_sla: "neutral",
};

/** Unknown values are shown as stale: a source is never presented as current by mistake. */
export function freshnessOf(value: string): Freshness {
  return value in FRESHNESS_LABEL ? (value as Freshness) : "stale";
}

/** "36 hours", "2 days". */
export function every(hours: number): string {
  if (hours >= 48 && hours % 24 === 0) return `${hours / 24} days`;
  return hours === 1 ? "1 hour" : `${hours} hours`;
}

/** One sentence on how current a source is. */
export function freshnessDetail(source: SourceFreshness, when: (iso: string) => string): string {
  const status = freshnessOf(source.freshness);
  if (status === "never_synced" || source.last_synced_at === null) return "No successful sync yet.";
  const last = `Last synced ${when(source.last_synced_at)}`;
  const target = source.freshness_sla_hours;
  if (status === "no_sla" || target === null) return `${last}. No freshness target is set.`;
  if (status === "stale") {
    const since = source.stale_since ? ` It has been stale since ${when(source.stale_since)}.` : "";
    return `${last}; it should sync at least every ${every(target)}.${since}`;
  }
  return `${last}; it should sync at least every ${every(target)}.`;
}

/** Names of the sources whose numbers may be out of date. */
export function staleSources(sources: SourceFreshness[]): string[] {
  return sources.filter((s) => freshnessOf(s.freshness) === "stale").map((s) => s.name);
}

/** The warning shown with a value that stale sources fed. */
export function staleWarning(names: string[]): string | null {
  if (names.length === 0) return null;
  const list = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  const verb = names.length === 1 ? "has" : "have";
  return `${list} ${verb} not synced within the freshness target, so this value may be out of date.`;
}
