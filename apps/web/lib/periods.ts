const iso = (d: Date): string => d.toISOString().slice(0, 10);

/**
 * The last `days` complete days before `today` (UTC). Today is left out because
 * platforms keep revising the current day's numbers.
 */
export function defaultWindow(today: Date, days = 30): { start: string; end: string } {
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - 1));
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
