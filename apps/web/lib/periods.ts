import { todayIn } from "./when";

const iso = (d: Date): string => d.toISOString().slice(0, 10);

/**
 * The last `days` complete days before today in `timeZone` (UTC when not given), as Money
 * and "Your key numbers" count them: just after midnight in Kolkata it already ends on the
 * day that just closed, not a day earlier as UTC would. Today is left out because
 * platforms keep revising the current day's numbers. Pages that sit next to Sales and
 * Money pass the brand's zone, so they name the same days (w1-5).
 */
export function defaultWindow(now: Date, days = 30, timeZone = "UTC"): { start: string; end: string } {
  const end = new Date(`${todayIn(timeZone, now)}T00:00:00Z`);
  end.setUTCDate(end.getUTCDate() - 1);
  const start = new Date(end);
  start.setUTCDate(end.getUTCDate() - (days - 1));
  return { start: iso(start), end: iso(end) };
}

const dayFormat = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });

/** A calendar date in words: "1 Jan 2027". */
export function dayLabel(date: string): string {
  return dayFormat.format(new Date(`${date}T00:00:00Z`));
}

/** Both ends included: "1 Jan 2027 to 31 Mar 2027"; no end means open-ended. */
export function dateRange(start: string, end: string | null | undefined): string {
  return end ? `${dayLabel(start)} to ${dayLabel(end)}` : `From ${dayLabel(start)}, open-ended`;
}
