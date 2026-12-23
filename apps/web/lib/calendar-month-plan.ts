/**
 * How a month plan's posts read on its page: each rule a post breaks as its own sentence, and
 * a day outside the plan's month with its month and year, so "1 Thu" is not read as a day of
 * the month being planned.
 */

/** A rule's message as a sentence: capital first letter, full stop at the end. */
export function issueSentence(message: string): string {
  const text = message.trim();
  if (!text) return "";
  const first = text.charAt(0).toUpperCase() + text.slice(1);
  return /[.!?]$/.test(first) ? first : `${first}.`;
}

/** The sentences of a post's issues, one each, without repeats. */
export function issueLines(issues: readonly { message: string }[]): string[] {
  return [...new Set(issues.map((i) => issueSentence(i.message)).filter(Boolean))];
}

const weekday = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", weekday: "short" });
const monthYear = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", month: "short", year: "numeric" });

/**
 * The day tile of a post: its day number and, under it, the weekday; for a day outside the
 * plan's month (YYYY-MM-DD of any day in it), the month and year instead.
 */
export function dayTile(day: string, month: string): { number: number; under: string; outside: boolean } {
  const date = new Date(`${day}T00:00:00Z`);
  const outside = day.slice(0, 7) !== month.slice(0, 7);
  return { number: Number(day.slice(8, 10)), under: outside ? monthYear.format(date) : weekday.format(date), outside };
}
