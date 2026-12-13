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
