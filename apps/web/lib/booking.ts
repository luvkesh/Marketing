/**
 * Lead Hunter part 3: booking a call. The words and the small helpers the booking hours form,
 * the lead cards and the public booking page share. Times come from the API as UTC; they are
 * shown in the business's time zone, which the page names.
 */

export const WEEKDAYS: { key: string; label: string }[] = [
  { key: "1", label: "Monday" },
  { key: "2", label: "Tuesday" },
  { key: "3", label: "Wednesday" },
  { key: "4", label: "Thursday" },
  { key: "5", label: "Friday" },
  { key: "6", label: "Saturday" },
  { key: "7", label: "Sunday" },
];

export const CALL_MINUTES = [15, 20, 30, 45, 60] as const;
export const GAP_MINUTES = [0, 5, 10, 15, 30] as const;

const TOKEN = /^[A-Za-z0-9_-]{64}$/;
export const isBookToken = (value: string): boolean => TOKEN.test(value);

const CLOCK = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
export const isClock = (value: string): boolean => CLOCK.test(value);

/** "Monday 1 March" in the business's time zone. */
export function dayLabel(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-IN", { timeZone, weekday: "long", day: "numeric", month: "long" }).format(new Date(iso));
}

/** "10:30 am" in the business's time zone. */
export function clockLabel(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-IN", { timeZone, hour: "numeric", minute: "2-digit", hour12: true }).format(new Date(iso));
}

/** Free times by day, in the order they come (soonest first). */
export function byDay(free: string[], timeZone: string): { day: string; times: string[] }[] {
  const out: { day: string; times: string[] }[] = [];
  for (const iso of free) {
    const day = dayLabel(iso, timeZone);
    const last = out[out.length - 1];
    if (last && last.day === day) last.times.push(iso);
    else out.push({ day, times: [iso] });
  }
  return out;
}

/**
 * The hours form's fields, one span a day (`from_<day>`, `to_<day>`; both empty: closed),
 * as the API takes them. Returns an error for a day with one time but not the other.
 */
export function hoursFrom(get: (name: string) => string): { hours: Record<string, string[][]> } | { error: string } {
  const hours: Record<string, string[][]> = {};
  for (const { key, label } of WEEKDAYS) {
    const from = get(`from_${key}`);
    const to = get(`to_${key}`);
    if (!from && !to) {
      hours[key] = [];
      continue;
    }
    if (!isClock(from) || !isClock(to)) return { error: `${label}: give both times, or leave both empty.` };
    if (to <= from) return { error: `${label}: the end comes after the start.` };
    hours[key] = [[from, to]];
  }
  return { hours };
}

/** The problem codes the booking page can meet, in plain words for the person booking. */
export function bookingProblem(code: string | undefined): string {
  switch (code) {
    case "time_taken":
      return "Someone just took that time. Please pick another.";
    case "reach_required":
      return "Leave a phone number or an email so they can reach you.";
    case "name_required":
      return "Please tell them your name.";
    case "invalid_email":
      return "That email does not look right.";
    case "invalid_phone":
      return "That phone number does not look right.";
    case "too_many_requests":
      return "Too many tries. Please wait a minute and try again.";
    default:
      return "The call could not be booked. Please try again.";
  }
}

/** "2026-12-28": the calendar day of a time in the business's time zone. */
export function dayKey(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(iso));
}

/**
 * The next 7 days from `now` in the business's time zone, each with its calls in time order,
 * for a week calendar. A day with no calls has an empty list (never a made-up call).
 */
export function weekOfCalls<T extends { starts_at: string }>(
  calls: T[],
  timeZone: string,
  now: Date,
): { key: string; name: string; calls: T[] }[] {
  const name = new Intl.DateTimeFormat("en-IN", {
    timeZone,
    weekday: "short",
    day: "numeric",
  });
  const days: { key: string; name: string; calls: T[] }[] = [];
  for (let i = 0; days.length < 7 && i < 9; i++) {
    const at = new Date(now.getTime() + i * 86_400_000);
    const key = dayKey(at.toISOString(), timeZone);
    if (!days.some((d) => d.key === key))
      days.push({ key, name: name.format(at), calls: [] });
  }
  const byKey = new Map(days.map((d) => [d.key, d]));
  for (const c of [...calls].sort((a, b) =>
    a.starts_at.localeCompare(b.starts_at),
  )) {
    byKey.get(dayKey(c.starts_at, timeZone))?.calls.push(c);
  }
  return days;
}
