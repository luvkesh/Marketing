/**
 * How far a goal's number has moved from its starting point to its target. The latest
 * value comes from measurement (a MetricValue, with its classification and reason); this
 * only places it between two numbers the person typed, for a bar. A missing value or a
 * missing starting point gives no bar: missing is never zero.
 */

const iso = (d: Date) => d.toISOString().slice(0, 10);
const monthName = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", month: "long", year: "numeric" });

/** The last whole calendar month before `today` (YYYY-MM-DD): numbers of a month still running keep changing. */
export function lastFullMonth(today: string): { start: string; end: string; label: string } {
  const d = new Date(`${today}T00:00:00Z`);
  const start = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() - 1, 1));
  const end = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 0));
  return { start: iso(start), end: iso(end), label: monthName.format(start) };
}

export interface GoalMonth {
  start: string;
  end: string;
  label: string;
  /** The goal's own last whole month (it has ended), not the calendar's. */
  last: boolean;
  /** The month ended before the goal started (it started this month): context only. */
  before: boolean;
}

/**
 * The month a goal's numbers are shown for: the last whole month, or the goal's own last
 * whole month once it has ended. A goal that has not started yet (`today` is before its
 * first day) has none: null.
 */
export function monthForGoal(
  month: { start: string; end: string; label: string },
  goalStart: string,
  goalEnd: string,
  today: string,
): GoalMonth | null {
  if (goalStart > today) return null;
  let pick = { ...month, last: false };
  if (goalEnd < month.end) {
    // The goal ended before this month did: its last whole month.
    const end = new Date(`${goalEnd}T00:00:00Z`);
    const nextDay = new Date(end.getTime() + 86_400_000);
    const ref = nextDay.getUTCDate() === 1 ? nextDay : new Date(Date.UTC(end.getUTCFullYear(), end.getUTCMonth(), 1));
    pick = { ...lastFullMonth(iso(ref)), last: true };
  }
  return { ...pick, before: goalStart > pick.end };
}

export interface Progress {
  /** 0 to 100, for the bar's width. */
  percent: number;
  state: "reached" | "on_the_way" | "not_started" | "wrong_way";
  label: string;
}

const number = (value: string | number | null | undefined): number | null => {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
};

/** Works for numbers that should rise and for ones that should fall (the target says which). */
export function progress(
  baseline: string | number | null | undefined,
  target: string | number | null | undefined,
  latest: string | number | null | undefined,
): Progress | null {
  const [from, to, now] = [number(baseline), number(target), number(latest)];
  if (from === null || to === null || now === null || from === to) return null;
  const share = (now - from) / (to - from);
  if (share >= 1) return { percent: 100, state: "reached", label: "Target reached" };
  if (share < 0) return { percent: 0, state: "wrong_way", label: "Moving away from the target" };
  const percent = Math.round(share * 100);
  if (percent === 0) return { percent: 0, state: "not_started", label: "At the starting point" };
  return { percent, state: "on_the_way", label: `${percent}% of the way from the starting point to the target` };
}
