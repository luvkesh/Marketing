import type { Tone } from "@mos/ui";

export const PUBLICATION_STATUS: Record<string, { label: string; tone: Tone }> = {
  awaiting_approval: { label: "Awaiting approval", tone: "warning" },
  scheduled: { label: "Scheduled", tone: "info" },
  publishing: { label: "Publishing", tone: "info" },
  published: { label: "Published", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  unknown: { label: "Outcome unknown", tone: "warning" },
  held: { label: "Held", tone: "warning" },
  cancelled: { label: "Cancelled", tone: "neutral" },
  deleted: { label: "Deleted", tone: "neutral" },
  awaiting_person: { label: "To post by hand", tone: "warning" },
  posted_by_person: { label: "Posted by hand", tone: "success" },
};

export const publicationStatus = (status: string) => {
  const known = PUBLICATION_STATUS[status];
  if (known) return known;
  const words = status.replaceAll("_", " ");
  return { label: words.charAt(0).toUpperCase() + words.slice(1), tone: "neutral" as Tone };
};

// The copy fields that name a post, in the order they are looked at.
const HEADLINE_FIELDS = ["headline", "title", "subject", "hook", "text", "caption", "body", "description"];

/**
 * What a post is about, from its own copy: the first line of its headline (or title,
 * subject, hook, text…), cut at about 60 characters. Two posts on one channel differ here
 * (t4-10). Null when the copy has no text.
 */
export function postHeadline(content: Record<string, unknown> | null | undefined, max = 60): string | null {
  const copy = content?.["copy"];
  if (!copy || typeof copy !== "object") return null;
  const fields = copy as Record<string, unknown>;
  const ordered = [...HEADLINE_FIELDS, ...Object.keys(fields).filter((k) => !HEADLINE_FIELDS.includes(k))];
  for (const field of ordered) {
    const value = fields[field];
    const text = typeof value === "string" ? value : Array.isArray(value) ? value.find((v) => typeof v === "string" && v.trim()) : null;
    if (typeof text !== "string") continue;
    const line = text
      .split("\n")
      .map((l) => l.trim())
      .find((l) => l !== "");
    if (!line) continue;
    if (line.length <= max) return line;
    const cut = line.slice(0, max);
    const space = cut.lastIndexOf(" ");
    return `${(space > max / 2 ? cut.slice(0, space) : cut).trimEnd()}…`;
  }
  return null;
}

/** What "Mark as posted" takes as the post's link on each channel: the platform's own link
 * form, or, where a post has none (email, the website, Viber, LINE), any https address. The
 * API checks the same forms (publishing/service.py POST_LINKS). */
const POST_LINK_FORMS: Record<string, string> = {
  instagram: "The post's link, like https://www.instagram.com/p/…",
  facebook: "The post's link, like https://www.facebook.com/…/posts/…",
  linkedin: "The post's link, like https://www.linkedin.com/feed/update/…",
  x: "The post's link, like https://x.com/name/status/…",
  youtube: "The video's link, like https://youtu.be/… or https://www.youtube.com/watch?v=…",
  whatsapp: "The channel's link, like https://whatsapp.com/channel/…",
  discord: "The message's link (Copy Message Link), like https://discord.com/channels/…/…/…",
  telegram: "The message's link, like https://t.me/channel/123",
  bluesky: "The post's link, like https://bsky.app/profile/name/post/…",
  mastodon: "The post's link on its server, like https://mastodon.social/@name/123…",
  email: "Email has no post link: give the “view in browser” page or another https page that shows it.",
  website: "The page's https address.",
};

export const postLinkHint = (channel: string): string =>
  POST_LINK_FORMS[channel] ?? "This channel has no public post link: any https address that shows the post.";

/** The link text for a post's own address: one a person gave is not verified (t4-11). */
export const postLinkText = (status: string): string =>
  status === "posted_by_person" ? "Open the post (not verified)" : "Open the post";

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

/**
 * "2027-01-05T10:00" in `timeZone` → "2027-01-05T10:00:00+05:30" (what the API wants).
 *
 * The same rule as the API (Python's `fold=0`, planning/calendar.py `to_instant`), so the
 * Calendar and the Publishing card store the same instant:
 * - a time that happens twice when clocks go back is the first one;
 * - a time that does not exist when clocks go forward moves forward by the gap
 *   ("02:30" on a day New York skips 02:00-03:00 becomes "03:30:00-04:00").
 * The returned wall time is the one that will really be used; `gapMoved` says when it moved.
 */
export function withOffset(local: string, timeZone: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(local);
  if (!match) return null;
  const [y, mo, d, h, mi] = match.slice(1).map(Number) as [number, number, number, number, number];
  const naive = Date.UTC(y, mo - 1, d, h, mi);
  const day = 26 * 3_600_000;
  // The offsets before and after any clock change near this day.
  const before = offsetMinutes(timeZone, naive - day);
  const after = offsetMinutes(timeZone, naive + day);
  const valid = [before, after].filter((o) => offsetMinutes(timeZone, naive - o * 60_000) === o);
  // The first of two times is the larger offset; a time in the gap uses the offset before it.
  const offset = valid.length > 0 ? Math.max(...valid) : before;
  const instant = naive - offset * 60_000;
  const real = offsetMinutes(timeZone, instant);
  const wall = new Date(instant + real * 60_000).toISOString().slice(0, 16);
  const sign = real >= 0 ? "+" : "-";
  const abs = Math.abs(real);
  const hh = String(Math.floor(abs / 60)).padStart(2, "0");
  const mm = String(abs % 60).padStart(2, "0");
  return `${wall}:00${sign}${hh}:${mm}`;
}

/** True when `local` does not exist in `timeZone` (clocks go forward) and moves forward. */
export function gapMoved(local: string, timeZone: string): boolean {
  const out = withOffset(local, timeZone);
  return out !== null && out.slice(0, 16) !== local.slice(0, 16);
}

/** A sentence to add after "Scheduled." when the chosen time was moved forward, else "". */
export function gapNote(local: string, timeZone: string): string {
  const out = withOffset(local, timeZone);
  if (out === null || !gapMoved(local, timeZone)) return "";
  return ` ${local.slice(11, 16)} does not exist that day (the clocks go forward), so ${out.slice(11, 16)} is used.`;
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

/**
 * The time "Try again at" starts with: a quarter of an hour from now, on the next five
 * minutes, in the brand's time zone. An empty field there looked filled in on Safari and
 * then asked to be filled (w1 #3), and a near time is what a retry usually wants.
 */
export function retryAt(now: Date, timeZone: string): string {
  const step = 5 * 60_000;
  const at = Math.ceil((now.getTime() + 15 * 60_000) / step) * step;
  return localInput(new Date(at).toISOString(), timeZone);
}

/**
 * The "When" field's starting value: the calendar's time while it is still ahead, so the
 * field is not left empty (Safari draws a grey sample date in an empty one, t5-12).
 */
export function calendarInput(at: string | null | undefined, timeZone: string, now: Date): string | undefined {
  if (!at) return undefined;
  const when = Date.parse(at);
  return Number.isFinite(when) && when > now.getTime() ? localInput(at, timeZone) : undefined;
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
  /** The account's name (with "(demo)"), or "No account". */
  name: string;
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
      name: `${a.display_name}${demo}`,
      // The mode first, so a narrow field that cuts the label still shows it.
      label: `${f.mode === "api" ? "Automatically" : "A person posts it"}: ${a.display_name}${demo}`,
      mode: f.mode,
      reason: f.reason,
    });
  }
  // Working accounts that post automatically first, then those a person posts on, and last
  // those with a reason (an expired sign-in…), so the default is the first working one (r2-N4).
  const rank = (d: Destination) => (d.mode === "api" ? 0 : d.reason ? 2 : 1);
  out.sort((a, b) => rank(a) - rank(b));
  out.push({ value: "", name: "No account", label: "A person posts it: no account", mode: "assisted", reason: "" });
  return out;
}

/** The places a channel version can still be scheduled: not one where it is already going
 * out or live (the API refuses a second one, `already_scheduled`). "" is "by hand". */
export function freeDestinations(
  choices: readonly Destination[],
  publications: readonly { integration_account_id?: string | null; status: string }[],
): Destination[] {
  const taken = new Set(publications.filter((p) => LIVE.has(p.status)).map((p) => p.integration_account_id ?? ""));
  return choices.filter((c) => !taken.has(c.value));
}

interface Supersedable {
  id?: string;
  status: string;
  adaptation_id?: string;
  integration_account_id?: string | null;
  created_at?: string;
}

/** Failed publications that a later publication of the same channel version to the same
 * place has replaced (scheduled again): they no longer need a person. */
export function supersededIds(rows: readonly Supersedable[]): Set<string> {
  const out = new Set<string>();
  for (const r of rows) {
    if (r.status !== "failed" || !r.id || !r.adaptation_id || !r.created_at) continue;
    const later = rows.some(
      (o) =>
        o.id !== r.id &&
        o.status !== "cancelled" &&
        o.adaptation_id === r.adaptation_id &&
        (o.integration_account_id ?? null) === (r.integration_account_id ?? null) &&
        !!o.created_at &&
        Date.parse(o.created_at) > Date.parse(r.created_at!),
    );
    if (later) out.add(r.id);
  }
  return out;
}

/** Statuses a person must act on: held, failed, or waiting to be posted by hand. An unknown
 * outcome is being checked by the system and an awaiting approval waits on the approver,
 * so neither is counted here (t4-8). */
export const PERSON_MUST_ACT = new Set(["held", "failed", "awaiting_person"]);

/** The publications a person must act on: held, failed (and not scheduled again) or
 * waiting to be posted by hand. */
export function needingAttention<T extends Supersedable>(rows: readonly T[]): T[] {
  const replaced = supersededIds(rows);
  return rows.filter((r) => PERSON_MUST_ACT.has(r.status) && !(r.id && replaced.has(r.id)));
}

/** The Publishing page's headline: how many publications a person must act on, then, apart,
 * those waiting on an approval or being checked by the system. Null when there is none. */
export function attentionHeadline(rows: readonly Supersedable[]): string | null {
  const act = needingAttention(rows).length;
  const approval = rows.filter((r) => r.status === "awaiting_approval").length;
  const checking = rows.filter((r) => r.status === "unknown").length;
  const parts: string[] = [];
  if (act) parts.push(act === 1 ? "1 publication needs a person." : `${act} publications need a person.`);
  if (approval) parts.push(approval === 1 ? "1 waits for an approval." : `${approval} wait for an approval.`);
  if (checking)
    parts.push(
      checking === 1
        ? "1 is being checked: we are finding out whether it went out."
        : `${checking} are being checked: we are finding out whether they went out.`,
    );
  return parts.length ? parts.join(" ") : null;
}

/** Statuses a person should look at first: something stopped or waits on someone. */
export const NEEDS_ATTENTION = new Set(["held", "failed", "unknown", "awaiting_person", "awaiting_approval"]);

/** The publications list order: what needs a person first, then soonest first. */
export function byUrgency<T extends Supersedable & { scheduled_at: string }>(rows: readonly T[]): T[] {
  const replaced = supersededIds(rows);
  const rank = (r: T) =>
    NEEDS_ATTENTION.has(r.status) && !(r.id && replaced.has(r.id))
      ? 0
      : RESCHEDULABLE.has(r.status) || r.status === "publishing"
        ? 1
        : 2;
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

/** What the calendar shows on an entry about its posts (backlog 5.4.7): the most urgent of
 * its publications, ignoring cancelled and deleted ones. */
export interface PostMark {
  label: string;
  tone: Tone;
}

type MarkRow = Supersedable & { calendar_entry_id: string; channel?: string };

/** How urgent a publication's status is for its entry's mark (0 = most), or null for none.
 * An unknown outcome is one the app checks again by itself before trying again, so it does
 * not ask a person to act. */
function markRank(status: string): [number, PostMark] | null {
  if (status === "held" || status === "failed") return [0, { label: "Post needs a person", tone: "danger" }];
  if (status === "awaiting_person") return [1, { label: "To post by hand", tone: "warning" }];
  if (status === "awaiting_approval") return [2, { label: "Post awaiting approval", tone: "warning" }];
  if (status === "unknown") return [3, { label: "Checking if posted", tone: "info" }];
  if (status === "scheduled" || status === "publishing") return [4, { label: "Post scheduled", tone: "info" }];
  if (status === "published" || status === "posted_by_person") return [5, { label: "Posted", tone: "success" }];
  return null;
}

/** Each entry's mark. With `channels` (entry id to the entry's own channel), only posts on
 * the entry's channel count: a version made for another channel from the same content (an X
 * post of a LinkedIn entry) is not the entry's post, so its failure does not mark it. */
export function postMarks(rows: readonly MarkRow[], channels?: ReadonlyMap<string, string>): Map<string, PostMark> {
  const replaced = supersededIds(rows);
  const best = new Map<string, [number, PostMark]>();
  for (const r of rows) {
    if (r.id && replaced.has(r.id)) continue;
    const own = channels?.get(r.calendar_entry_id);
    if (own !== undefined && r.channel !== undefined && r.channel !== own) continue;
    const found = markRank(r.status);
    if (!found) continue;
    const now = best.get(r.calendar_entry_id);
    if (!now || found[0] < now[0]) best.set(r.calendar_entry_id, found);
  }
  return new Map([...best].map(([id, [, mark]]) => [id, mark]));
}

/** How many tries a publication has had, when it is worth saying. */
export function attemptsText(p: { attempts: number; status: string }): string | null {
  if (p.attempts === 0) return null;
  if (p.attempts === 1 && !["unknown", "failed", "held"].includes(p.status)) return null;
  if (p.status === "published") return `Went out on try ${p.attempts}`;
  if (p.attempts === 1) return "Tried once";
  // The limit matters only while it may still be tried again.
  return ["unknown", "publishing", "scheduled"].includes(p.status)
    ? `Tried ${p.attempts} of at most 5 times`
    : `Tried ${p.attempts} times`;
}

/** An assisted post's copy, field by field, as the person pastes it: lists one item per line. */
export function postCopy(content: Record<string, unknown>): { field: string; text: string }[] {
  const copy = content["copy"];
  if (!copy || typeof copy !== "object") return [];
  return Object.entries(copy as Record<string, unknown>).flatMap(([field, value]) => {
    if (typeof value === "string") return value.trim() ? [{ field, text: value }] : [];
    if (Array.isArray(value)) {
      const items = value.filter((v): v is string => typeof v === "string" && v.trim() !== "");
      return items.length ? [{ field, text: items.join("\n") }] : [];
    }
    return [];
  });
}

/** The media an assisted post shows, in order: asset version ids and types. */
export function postMedia(content: Record<string, unknown>): { id: string; mime: string | null }[] {
  const media = content["media"];
  if (!Array.isArray(media)) return [];
  return media.flatMap((m) => {
    if (!m || typeof m !== "object") return [];
    const item = m as Record<string, unknown>;
    const id = item["asset_version_id"];
    return typeof id === "string" ? [{ id, mime: typeof item["mime"] === "string" ? item["mime"] : null }] : [];
  });
}

type Change = {
  kind: string;
  status: string;
  reason: string | null;
  attempts: number;
};

/** A change to a published post (backlog 5.3.3), as one line: what it does and where it is. */
export function changeText(change: Change, version: number | null): { text: string; tone: Tone } {
  const what =
    change.kind === "delete" ? "Delete the post" : version ? `Update the post to v${version}` : "Update the post";
  switch (change.status) {
    case "queued":
      return { text: `${what}: on its way, through your controls.`, tone: "info" };
    case "awaiting_approval":
      return { text: `${what}: waiting for an approval.`, tone: "warning" };
    case "unknown":
      return { text: `${what}: ${change.reason ?? "no answer yet. Trying again."}`, tone: "warning" };
    case "done":
      return {
        text: change.kind === "delete" ? "Deleted from the platform (checked)." : `Updated to v${version ?? "?"} (checked).`,
        tone: "success",
      };
    case "failed":
      return { text: `${what} failed: ${change.reason ?? "no reason given"}`, tone: "danger" };
    default:
      return { text: `${what}: ${change.status.replaceAll("_", " ")}.`, tone: "neutral" };
  }
}

/**
 * The badge before a change's line: where it is, in a word, never the raw kind ("delete").
 * A finished delete is neutral: a post taken down is not good news in green.
 */
export function changeBadge(change: Change): { label: string; tone: Tone } {
  switch (change.status) {
    case "queued":
      return { label: "On its way", tone: "info" };
    case "awaiting_approval":
      return { label: "Waiting", tone: "warning" };
    case "unknown":
      return { label: "Checking", tone: "warning" };
    case "done":
      return change.kind === "delete" ? { label: "Taken down", tone: "neutral" } : { label: "Updated", tone: "success" };
    case "failed":
      return { label: "Failed", tone: "danger" };
    default:
      return { label: change.kind === "delete" ? "Take down" : "Update", tone: "neutral" };
  }
}

/** Whether a change is still on its way (one at a time per post). */
export const CHANGE_OPEN = new Set(["queued", "awaiting_approval", "unknown"]);
