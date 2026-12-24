/**
 * Times that have already passed, on the brand's own clock. The API accepts an entry planned
 * for a past time (a post that went out by hand can be recorded, and the campaign creator and
 * month plans leave such times out themselves); the Calendar says so when it happens and marks
 * a planned entry whose time has passed, so it does not look like a post still to come.
 */

/** The wall-clock time now in a time zone, as the API writes planned times: YYYY-MM-DDTHH:MM:SS. */
export function nowIn(timeZone: string, now: Date = new Date()): string {
  const read = (zone: string) => {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: zone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    }).formatToParts(now);
    const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "00";
    return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}:${get("second")}`;
  };
  try {
    return read(timeZone);
  } catch {
    return read("UTC");
  }
}

/** Whether a planned time (the brand's wall clock) is at or before `now` (from nowIn). */
export const hasPassed = (plannedLocal: string, now: string): boolean => plannedLocal.slice(0, 19) <= now.slice(0, 19);

/** The tag on a missed entry, the same in every Calendar view (Month, Week, List, Board). */
export const TIME_PASSED = "Time passed";
/** The same in a chip's accessible name and tooltip. */
export const TIME_PASSED_WORDS = "its time has passed";

/** A planned entry whose time passed without it going further: shown as missed. An entry
 * with a post (scheduled, posted, waiting for a person: `mark`, from lib/publishing postMarks)
 * did go further, so its time passing is not a miss: the post's own mark says how it went. */
export const isOverdue = (e: { status: string; planned_local: string }, now: string, mark?: unknown): boolean =>
  !mark && e.status === "planned" && hasPassed(e.planned_local, now);

/** The sentence a success message adds when the time chosen has already passed; else "". */
export function pastNote(e: { status: string; planned_local: string; timezone: string }, now: Date = new Date()): string {
  if (e.status === "cancelled" || !hasPassed(e.planned_local, nowIn(e.timezone, now))) return "";
  return " Its time has already passed, so it will not go out then: pick a later time if it should still go out.";
}
