import type { Tone } from "@mos/ui";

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

/** Where planning stands for an event (rule season-plan@1), in plain words. */
export function behindLabel(behind: string | null, planned: number): { label: string; tone: Tone } {
  if (planned > 0) return { label: `${planned} ${planned === 1 ? "post" : "posts"} planned`, tone: "success" };
  if (behind === "publish") return { label: "Late: posts should be out", tone: "danger" };
  if (behind === "brief") return { label: "Behind: brief it now", tone: "warning" };
  if (behind === "plan") return { label: "Time to start planning", tone: "info" };
  return { label: "Not yet", tone: "neutral" };
}

const day = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });

/** "29 Oct 2027", or "1 Oct 2027 to 15 Nov 2027". */
export function datesText(starts: string, ends: string): string {
  return starts === ends ? day(starts) : `${day(starts)} to ${day(ends)}`;
}

export { day as dayText };
