import { addDays } from "@/lib/calendar";

// Gaps in the plan, worked out from the calendar entries alone: stretches of days with
// nothing planned, and channels that were in use and have gone quiet. Nothing here is a
// guess about results; it only says where the calendar is empty.

export const GAP_DAYS_AHEAD = 14;
export const GAP_DAYS_BACK = 28;
/** A stretch shorter than this is ordinary breathing room, not a gap. */
export const GAP_MIN_RUN = 3;

interface Planned {
  planned_local: string;
  status: string;
  channel: string;
}

export interface QuietRun {
  from: string;
  to: string;
  days: number;
}
export interface QuietChannel {
  channel: string;
  /** The day it last had an entry, before today. */
  last: string;
}
export interface Gaps {
  runs: QuietRun[];
  channels: QuietChannel[];
}

/**
 * Gaps from today for the next two weeks. A business with nothing on its calendar at all
 * has no gaps to report (the empty calendar already says so).
 */
export function contentGaps(entries: Planned[], today: string): Gaps {
  const live = entries.filter((e) => e.status !== "cancelled");
  if (live.length === 0) return { runs: [], channels: [] };
  const end = addDays(today, GAP_DAYS_AHEAD - 1);
  const day = (e: Planned) => e.planned_local.slice(0, 10);
  const ahead = live.filter((e) => day(e) >= today && day(e) <= end);

  const busy = new Set(ahead.map(day));
  const runs: QuietRun[] = [];
  let from: string | null = null;
  for (let i = 0; i <= GAP_DAYS_AHEAD; i++) {
    const d = addDays(today, i);
    const quiet = i < GAP_DAYS_AHEAD && !busy.has(d);
    if (quiet && from === null) from = d;
    if (!quiet && from !== null) {
      const days = Math.round((Date.parse(d) - Date.parse(from)) / 86_400_000);
      if (days >= GAP_MIN_RUN) runs.push({ from, to: addDays(d, -1), days });
      from = null;
    }
  }

  const planned = new Set(ahead.map((e) => e.channel));
  const last = new Map<string, string>();
  for (const e of live) {
    const d = day(e);
    if (d >= today || d < addDays(today, -GAP_DAYS_BACK) || planned.has(e.channel)) continue;
    if (d > (last.get(e.channel) ?? "")) last.set(e.channel, d);
  }
  const channels = [...last].map(([channel, d]) => ({ channel, last: d })).sort((a, b) => a.channel.localeCompare(b.channel));
  return { runs, channels };
}

/** How many entries a day has on one channel with one status, counted by the API with no cap. */
export interface DayCount {
  day: string;
  channel: string;
  status: string;
  entries: number;
}

/**
 * The day counts as one stand-in entry per day, channel and status, which is all
 * {@link contentGaps} reads: gaps come from every entry, not from a list that stops at a cap.
 */
export function plannedFromCounts(days: DayCount[]): Planned[] {
  return days.filter((d) => d.entries > 0).map((d) => ({ planned_local: d.day, status: d.status, channel: d.channel }));
}

export interface NotShown {
  /** Entries the period has in all. */
  total: number;
  /** Entries the page got (the list stops at a cap). */
  shown: number;
  /** Per day, the entries the page does not show. */
  perDay: Record<string, number>;
}

/**
 * What a capped list leaves out (bug t5-8): null when every entry is shown. The page then
 * says how many are missing instead of showing full days as empty.
 */
export function notShown(entries: { planned_local: string }[], days: DayCount[]): NotShown | null {
  const total = days.reduce((n, d) => n + d.entries, 0);
  if (total <= entries.length) return null;
  const perDay: Record<string, number> = {};
  for (const d of days) perDay[d.day] = (perDay[d.day] ?? 0) + d.entries;
  for (const e of entries) {
    const day = e.planned_local.slice(0, 10);
    if (perDay[day] !== undefined) perDay[day] -= 1;
  }
  for (const [day, n] of Object.entries(perDay)) if (n <= 0) delete perDay[day];
  return { total, shown: entries.length, perDay };
}
