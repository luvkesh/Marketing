import type { Tone } from "@mos/ui";

export const PUBLICATION_STATUS: Record<string, { label: string; tone: Tone }> = {
  awaiting_approval: { label: "awaiting approval", tone: "warning" },
  scheduled: { label: "scheduled", tone: "info" },
  publishing: { label: "publishing", tone: "info" },
  published: { label: "published", tone: "success" },
  failed: { label: "failed", tone: "danger" },
  unknown: { label: "outcome unknown", tone: "warning" },
  held: { label: "held", tone: "warning" },
  cancelled: { label: "cancelled", tone: "neutral" },
  deleted: { label: "deleted", tone: "neutral" },
  awaiting_person: { label: "to post by hand", tone: "warning" },
  posted_by_person: { label: "posted by hand", tone: "success" },
};

export const publicationStatus = (status: string) =>
  PUBLICATION_STATUS[status] ?? { label: status.replaceAll("_", " "), tone: "neutral" as Tone };

export const CANCELLABLE = new Set(["awaiting_approval", "scheduled", "held", "awaiting_person"]);
export const RESCHEDULABLE = new Set(["awaiting_approval", "scheduled", "held", "awaiting_person"]);
/** Statuses where the post is, or may be, live: a second one is refused. */
export const LIVE = new Set([...RESCHEDULABLE, "publishing", "unknown", "published", "posted_by_person"]);

/** Minutes east of UTC that `timeZone` is at `instant`. */
function offsetMinutes(timeZone: string, instant: number): number {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(new Date(instant));
  const get = (type: string) => Number(parts.find((p) => p.type === type)?.value ?? 0);
  const asUtc = Date.UTC(get("year"), get("month") - 1, get("day"), get("hour"), get("minute"), get("second"));
  return Math.round((asUtc - instant) / 60_000);
}

/** "2027-01-05T10:00" in `timeZone` → "2027-01-05T10:00:00+05:30" (what the API wants). */
export function withOffset(local: string, timeZone: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(local);
  if (!match) return null;
  const [y, mo, d, h, mi] = match.slice(1).map(Number) as [number, number, number, number, number];
  const naive = Date.UTC(y, mo - 1, d, h, mi);
  // Two passes settle the offset around daylight-saving changes.
  let offset = offsetMinutes(timeZone, naive);
  offset = offsetMinutes(timeZone, naive - offset * 60_000);
  const sign = offset >= 0 ? "+" : "-";
  const abs = Math.abs(offset);
  const hh = String(Math.floor(abs / 60)).padStart(2, "0");
  const mm = String(abs % 60).padStart(2, "0");
  return `${match[0]}:00${sign}${hh}:${mm}`;
}

/** An instant shown in a time zone: "5 Jan 2027, 10:00 IST". */
export function inZone(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-IN", {
    timeZone,
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZoneName: "short",
  }).format(new Date(iso));
}

/** The value of a datetime-local input for an instant in a time zone. */
export function localInput(iso: string, timeZone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).formatToParts(new Date(iso));
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}`;
}

interface AccountFormats {
  account_id: string;
  display_name: string;
  channel: string;
  data_realm: string;
  formats: { format: string; mode: "api" | "assisted"; reason: string }[];
}

export interface Destination {
  value: string;
  label: string;
  mode: "api" | "assisted";
  reason: string;
}

/** Where an adaptation can go: each account on its channel (by API or by a person, with
 * the reason), then "a person posts it" without an account. */
export function destinations(accounts: readonly AccountFormats[], channel: string, format: string): Destination[] {
  const out: Destination[] = [];
  for (const a of accounts) {
    if (a.channel !== channel) continue;
    const f = a.formats.find((x) => x.format === format);
    if (!f) continue;
    const demo = a.data_realm === "demo" ? " (demo)" : "";
    out.push({
      value: a.account_id,
      label: `${a.display_name}${demo}: ${f.mode === "api" ? "publish automatically" : "a person posts it"}`,
      mode: f.mode,
      reason: f.reason,
    });
  }
  out.push({ value: "", label: "No account: a person posts it", mode: "assisted", reason: "" });
  return out;
}

/** Roles with `actions.execute` (mos.iam.permissions); the API checks it again. */
export const PUBLISHING_ROLES: readonly string[] = ["owner", "admin", "marketer"];

/** Statuses a person should look at first: something stopped or waits on someone. */
export const NEEDS_ATTENTION = new Set(["held", "failed", "unknown", "awaiting_person", "awaiting_approval"]);

/** The publications list order: what needs a person first, then soonest first. */
export function byUrgency<T extends { status: string; scheduled_at: string }>(rows: readonly T[]): T[] {
  const rank = (r: T) => (NEEDS_ATTENTION.has(r.status) ? 0 : RESCHEDULABLE.has(r.status) || r.status === "publishing" ? 1 : 2);
  return [...rows].sort((a, b) => {
    const byRank = rank(a) - rank(b);
    if (byRank !== 0) return byRank;
    const ta = Date.parse(a.scheduled_at);
    const tb = Date.parse(b.scheduled_at);
    // Open work soonest first; finished work newest first.
    return rank(a) === 2 ? tb - ta : ta - tb;
  });
}

/** The KPIs a published post shows (API `mos.measurement.posts.POST_KPIS`). */
export const POST_KPI_LABEL: Record<string, string> = {
  impressions: "Impressions",
  er_impressions: "Engagement rate (impressions)",
  er_reach: "Engagement rate (reach)",
  ctr: "Click-through rate",
};
