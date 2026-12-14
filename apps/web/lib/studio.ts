import type { Tone } from "@mos/ui";

export const BRIEF_TONE: Record<string, Tone> = {
  draft: "neutral",
  in_review: "info",
  approved: "success",
  rejected: "danger",
  superseded: "neutral",
};

export const CONTENT_TONE: Record<string, Tone> = {
  draft: "neutral",
  in_qa: "info",
  approved: "success",
  rejected: "danger",
  superseded: "neutral",
};

export const STATUS_LABEL: Record<string, string> = {
  draft: "draft",
  in_review: "in review",
  in_qa: "in QA",
  approved: "approved",
  rejected: "rejected",
  superseded: "superseded",
};

/** Briefs first by what needs a person: in review, drafts, then the rest, newest first. */
const ORDER = ["in_review", "draft", "rejected", "approved", "superseded"];
export function byAttention<T extends { status: string; created_at: string }>(rows: readonly T[]): T[] {
  return [...rows].sort(
    (a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || b.created_at.localeCompare(a.created_at),
  );
}

/** "2027-01-05T10:00:00" → "5 Jan 2027, 10:00" (the brand's wall clock, as the API gives it). */
export function wallClock(local: string): string {
  const [day, time = ""] = local.split("T");
  const [y, m, d] = (day ?? "").split("-").map(Number);
  if (!y || !m || !d) return local;
  const month = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m - 1];
  return `${d} ${month} ${y}${time ? `, ${time.slice(0, 5)}` : ""}`;
}

const DAY = 86_400_000;
const isoDay = (date: Date): string => date.toISOString().slice(0, 10);

/** Calendar entries a brief can be started for: from a week ago to six months ahead. */
export function entryWindow(now: Date): { from: string; to: string } {
  return { from: isoDay(new Date(now.getTime() - 7 * DAY)), to: isoDay(new Date(now.getTime() + 180 * DAY)) };
}
