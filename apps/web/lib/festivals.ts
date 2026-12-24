import type { Tone } from "@mos/ui";

import type { FieldLabels } from "@/lib/form";
import { todayIn } from "@/lib/when";

/** The date form's own labels for the API's field names (bug t2-15). */
export const EVENT_LABELS: FieldLabels = {
  name: "Name",
  starts_on: "First day",
  ends_on: "Last day",
  lead_days: "Days ahead to plan",
  regions: "Where",
  note: "Note",
};

const KINDS: Readonly<Record<string, string>> = {
  festival: "Festival",
  holiday: "Public holiday",
  travel_season: "Travel season",
  sale: "Sale",
};

export const EVENT_KINDS = Object.entries(KINDS).map(([value, label]) => ({ value, label }));

export function kindLabel(kind: string): string {
  return KINDS[kind] ?? kind;
}

/**
 * Where planning stands for an event (rule season-plan@3), in plain words. The count is of
 * its posts on the calendar, ideas included (so not "planned"): their topic or brief names the event.
 */
export function behindLabel(behind: string | null, planned: number): { label: string; tone: Tone } {
  if (planned > 0) return { label: `${planned} ${planned === 1 ? "post" : "posts"} on the calendar for it`, tone: "success" };
  if (behind === "publish") return { label: "Late: posts should be out", tone: "danger" };
  if (behind === "brief") return { label: "Behind: brief it now", tone: "warning" };
  if (behind === "plan") return { label: "Time to start planning", tone: "info" };
  return { label: "Not yet", tone: "neutral" };
}

/** The time a new post for an event starts at, unless it is today (see `firstPostSlot`). */
export const POST_TIME = "10:00";

function addDay(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

/**
 * When a post for an event should be planned by default: its first-post day at 10:00, or,
 * when that day has passed or is today, the next whole hour from now in the brand's zone
 * (10:00 at the earliest; tomorrow at 10:00 once today is over). A post at a time already
 * past will not go out (bug t2-7).
 */
export function firstPostSlot(publishBy: string, timeZone: string, now: Date = new Date()): { date: string; time: string } {
  const today = todayIn(timeZone, now);
  if (publishBy > today) return { date: publishBy, time: POST_TIME };
  let hour: number;
  try {
    hour = Number(new Intl.DateTimeFormat("en-GB", { hour: "2-digit", hourCycle: "h23", timeZone }).format(now));
  } catch {
    hour = now.getUTCHours();
  }
  const next = Math.max(hour + 1, Number(POST_TIME.slice(0, 2)));
  if (next > 23) return { date: addDay(today), time: POST_TIME };
  return { date: today, time: `${String(next).padStart(2, "0")}:00` };
}

const day = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });

/** "29 Oct 2027", or "1 Oct 2027 to 15 Nov 2027". */
export function datesText(starts: string, ends: string): string {
  return starts === ends ? day(starts) : `${day(starts)} to ${day(ends)}`;
}

export { day as dayText };

/** A place code the API takes (SeasonEventIn.regions): "IN" or "IN-KL". */
const REGION = /^[A-Za-z]{2}(-[A-Za-z0-9]{1,3})?$/;

/** Why a date cannot be saved, in plain words, before the API is asked; null when it can. */
export function eventProblem(body: { name: string; regions: string[] }): string | null {
  if (!body.name.trim()) return "Give the date a name.";
  const bad = body.regions.find((r) => !REGION.test(r));
  if (bad) return `“${bad}” is not a place code. Use 2-letter country codes, or a country and state, for example IN or IN-KL.`;
  return null;
}
