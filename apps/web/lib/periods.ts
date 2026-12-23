const iso = (d: Date): string => d.toISOString().slice(0, 10);

/** The calendar day `at` falls on in `timeZone` ("2026-12-23"). */
function dayIn(at: Date, timeZone: string): { y: number; m: number; d: number } {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(at);
  const part = (t: string) => Number(parts.find((p) => p.type === t)?.value);
  return { y: part("year"), m: part("month") - 1, d: part("day") };
}

/**
 * The last `days` complete days before `today`, in `timeZone` (UTC when not given). Today
 * is left out because platforms keep revising the current day's numbers. Pages that sit
 * next to Sales and Money pass the brand's zone, so they name the same days (w1-5).
 */
export function defaultWindow(today: Date, days = 30, timeZone = "UTC"): { start: string; end: string } {
  const { y, m, d } = dayIn(today, timeZone);
  const end = new Date(Date.UTC(y, m, d - 1));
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
