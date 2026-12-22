/**
 * Moments in a brand's own time zone. A business in Dubai or London reads "approved at
 * 9:30 am" on its own clock, not India's: pages pass the brand's zone (lib/brand-time.ts)
 * instead of naming one.
 */

const FALLBACK = "UTC";

function formatter(timeZone: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  try {
    return new Intl.DateTimeFormat("en-IN", { ...options, timeZone });
  } catch {
    // An unknown zone name must not break a page; UTC is shown instead.
    return new Intl.DateTimeFormat("en-IN", { ...options, timeZone: FALLBACK });
  }
}

/** "19 Dec 2026, 10:11 pm" in the zone. */
export function dateTime(iso: string, timeZone: string): string {
  return formatter(timeZone, { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

/** "19 Dec 2026" in the zone. */
export function dateOnly(iso: string, timeZone: string): string {
  return formatter(timeZone, { dateStyle: "medium" }).format(new Date(iso));
}

/** Today's date in the zone, as YYYY-MM-DD (for date fields and comparisons). */
export function todayIn(timeZone: string, now: Date = new Date()): string {
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
  } catch {
    return now.toISOString().slice(0, 10);
  }
}

/**
 * A zone in plain words, from its city: "Asia/Kolkata" is "Kolkata time" and
 * "America/New_York" is "New York time". UTC stays "UTC".
 */
export function zoneName(timeZone: string): string {
  if (!timeZone || timeZone === "UTC" || timeZone === "Etc/UTC") return "UTC";
  const city = timeZone.split("/").at(-1)?.replaceAll("_", " ") ?? timeZone;
  return `${city} time`;
}

function zonePart(timeZone: string, style: "longGeneric" | "short", at: Date): string | null {
  try {
    const parts = new Intl.DateTimeFormat("en-IN", { timeZone, timeZoneName: style }).formatToParts(at);
    return parts.find((p) => p.type === "timeZoneName")?.value ?? null;
  } catch {
    return null;
  }
}

/**
 * A zone as people say it, from Intl: "Asia/Kolkata" is "India time (IST)", "Asia/Dubai"
 * "Gulf time (GST)" and "America/New_York" "Eastern time" (no letters where Intl has only
 * "GMT-5"). Falls back to the city ("Kolkata time") when Intl has no name.
 */
export function zoneLabel(timeZone: string, at: Date = new Date()): string {
  if (!timeZone || timeZone === "UTC" || timeZone === "Etc/UTC") return "UTC";
  const long = zonePart(timeZone, "longGeneric", at);
  if (!long || /^GMT/.test(long)) return zoneName(timeZone);
  const name = long.replace(/ (Standard )?Time$/, " time");
  const short = zonePart(timeZone, "short", at);
  return short && /^[A-Z]{2,5}$/.test(short) ? `${name} (${short})` : name;
}

/** "19 Dec 2026, 10:11 pm (Kolkata time)": a moment with the zone it is shown in. */
export function dateTimeIn(iso: string, timeZone: string): string {
  return `${dateTime(iso, timeZone)} (${zoneName(timeZone)})`;
}
