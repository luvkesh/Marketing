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
