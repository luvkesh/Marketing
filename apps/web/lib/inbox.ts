import type { Tone } from "@mos/ui";

import { escalationReason } from "@/lib/community";
import { count } from "@/lib/numbers";
import { CHANNEL_LABEL as REVIEW_CHANNEL } from "@/lib/reviews";

/**
 * One inbox (Reach idea 6): comments, private messages (WhatsApp, Instagram, Messenger), reviews and community threads that
 * wait for the brand, in one queue. The API sets each item's urgency in code; this file only
 * names things in plain words.
 */

export type InboxKind = "comment" | "message" | "review" | "thread";
export type InboxUrgency = "needs_person" | "complaint" | "question" | "other";

export const KIND_LABEL: Readonly<Record<InboxKind, string>> = {
  comment: "Comment",
  message: "Private message",
  review: "Review",
  thread: "Community thread",
};

const URGENCY: Readonly<Record<InboxUrgency, { label: string; tone: Tone }>> = {
  needs_person: { label: "Needs a person", tone: "danger" },
  complaint: { label: "Complaint", tone: "warning" },
  // Sorted by a question mark or the question category: not a category of its own.
  question: { label: "Asks something", tone: "info" },
  other: { label: "New", tone: "neutral" },
};

export function urgencyLabel(urgency: string): { label: string; tone: Tone } {
  return URGENCY[urgency as InboxUrgency] ?? { label: urgency, tone: "neutral" };
}

const PROGRESS: Readonly<Record<string, { label: string; tone: Tone } | null>> = {
  none: null,
  draft: { label: "A draft waits for a teammate to post it", tone: "warning" },
  approval: { label: "Waiting for approval", tone: "warning" },
  replying: { label: "Reply on its way", tone: "info" },
  failed: { label: "Last reply not sent", tone: "danger" },
  answered: { label: "Answered before", tone: "success" },
};

/** A reply waits for a person's yes in Approvals (the same words as on every other page). */
export const waitsForApproval = (progress: string): boolean => progress === "approval";

/** The item's latest reply was not sent (comments and WhatsApp messages). */
export const isNotSent = (progress: string): boolean => progress === "failed";

export function progressLabel(progress: string): { label: string; tone: Tone } | null {
  return PROGRESS[progress] ?? null;
}

const CHANNEL: Readonly<Record<string, string>> = {
  ...REVIEW_CHANNEL,
  instagram: "Instagram",
  facebook: "Facebook",
  linkedin: "LinkedIn",
  x: "X",
  threads: "Threads",
  youtube: "YouTube",
  whatsapp: "WhatsApp",
  instagram_dm: "Instagram",
  messenger: "Messenger",
  reddit: "Reddit",
  discord: "Discord",
  stackexchange: "Stack Exchange",
  hackernews: "Hacker News",
  web: "The web",
};

export function channelName(channel: string): string {
  return CHANNEL[channel] ?? channel.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

/** The key of the channel's official logo (lib/channel-brands.ts), where it has one. */
export function logoKey(channel: string): string {
  if (channel === "instagram_dm") return "instagram";
  return channel === "google_business" ? "google" : channel;
}

/** An Instagram or Messenger private message (WhatsApp's have their own tools). */
export function isMetaChat(channel: string): boolean {
  return channel === "instagram_dm" || channel === "messenger";
}

/** The platform filter: Instagram's or Facebook's comments and private messages. */
export const PLATFORM_FILTERS: readonly { value: "" | "instagram" | "facebook"; label: string }[] = [
  { value: "", label: "All platforms" },
  { value: "instagram", label: "Instagram" },
  { value: "facebook", label: "Facebook" },
];

export function platformFilter(value: string | undefined): "" | "instagram" | "facebook" {
  return PLATFORM_FILTERS.find((f) => f.value === value)?.value ?? "";
}

/** The filter tabs: everything, then by kind; `urgency` narrows to what needs a person. */
export const KIND_FILTERS: readonly { value: "" | InboxKind; label: string }[] = [
  { value: "", label: "Everything" },
  { value: "comment", label: "Comments" },
  { value: "message", label: "Private messages" },
  { value: "review", label: "Reviews" },
  { value: "thread", label: "Community threads" },
];

export function kindFilter(value: string | undefined): "" | InboxKind {
  return KIND_FILTERS.find((f) => f.value === value)?.value ?? "";
}

/** The link to a filtered inbox, keeping the other filters. */
export function inboxHref(base: string, kind: string, needsPerson: boolean, platform = ""): string {
  const query = new URLSearchParams();
  if (kind) query.set("kind", kind);
  if (needsPerson) query.set("urgency", "needs_person");
  if (platform) query.set("platform", platform);
  const q = query.toString();
  return `${base}/inbox${q ? `?${q}` : ""}`;
}

/** Where the item's full page is, with every tool it has there, opened at the item itself
 * (each page gives an item the anchor `<kind>-<id>`). */
export function ownPage(
  base: string,
  kind: InboxKind,
  id?: string,
  status?: string,
): { href: string; label: string } {
  if (kind === "review") return { href: `${base}/reviews${id ? `#review-${id}` : ""}`, label: "Open in Reviews" };
  if (kind === "thread") return { href: `${base}/conversations${id ? `#thread-${id}` : ""}`, label: "Open in Community threads" };
  // Comments & messages lists each status apart: open the list the item is in.
  const list = status === "escalated" || status === "new" ? `?status=${status}` : "";
  return { href: `${base}/community${list}${id ? `#comment-${id}` : ""}`, label: "Open in Comments & messages" };
}

/** "3 waiting, 1 needs a person", for the page's summary line. It counts everything, before
 * any filter; `filtered` says so in words when a filter is on. */
export function summary(counts: Readonly<Record<string, number>>, filtered = false): string {
  const all = counts.all ?? 0;
  // W2-5: messages nobody may answer are listed last and counted apart, not as waiting.
  const blocked = counts.blocked ?? 0;
  const apart = blocked
    ? ` ${blocked === 1 ? "1 message" : `${count(blocked)} messages`} cannot be answered: the customer stopped messages or is on the do-not-contact list.`
    : "";
  if (all === 0) return `Nothing is waiting.${apart}`;
  const person = counts.needs_person ?? 0;
  const head = `${filtered ? "In all, " : ""}${count(all)} waiting`;
  return `${person ? `${head}, ${count(person)} ${person === 1 ? "needs" : "need"} a person.` : `${head}.`}${apart}`;
}

/**
 * Said under a list that holds fewer than wait (speed hunt 3): "Showing the 50 most urgent
 * of 153,823." The counts are totals; the list is the most urgent first.
 */
export function shownLine(
  counts: Readonly<Record<string, number>>,
  kind: "" | InboxKind,
  needsPerson: boolean,
  shown: number,
): string {
  const total = kindCount(counts, kind, needsPerson);
  if (shown === 0 || total <= shown) return "";
  return `Showing the ${count(shown)} most urgent of ${count(total)}.`;
}

/** The longest reply each kind takes here: WhatsApp 4,096 characters, Instagram messages
 * 1,000 (bytes, checked again by the server), Messenger 1,999, Google Play 350. */
export function replyLimit(kind: InboxKind, channel: string): number | undefined {
  if (kind === "message" && channel === "instagram_dm") return 1000;
  if (kind === "message" && channel === "messenger") return 1999;
  if (kind === "message") return 4096;
  if (kind === "review" && channel === "google_play") return 350;
  return undefined;
}

/** After Meta's 24-hour window a person may still answer an Instagram or Messenger chat for
 * 6 more days (7 days from the customer's message), sent with Meta's human agent tag. */
export const PERSON_EXTRA_MS = 6 * 24 * 60 * 60 * 1000;

/** Where an Instagram or Messenger chat stands: "open" inside 24 hours, "person" while
 * only a person may answer, "closed" after 7 days. */
export function metaWindow(closesAt: string | null | undefined, now: number): "open" | "person" | "closed" {
  if (!closesAt) return "closed";
  const closes = Date.parse(closesAt);
  if (closes > now) return "open";
  return closes + PERSON_EXTRA_MS > now ? "person" : "closed";
}

/** A WhatsApp message can be answered from here only inside the 24-hour window; an Instagram
 * or Messenger message by a person within 7 days. */
export function canReplyNow(
  item: { kind: string; channel?: string; contact_id?: string | null; window_closes_at?: string | null },
  now: number,
): boolean {
  if (item.kind !== "message") return item.kind !== "thread";
  if (item.channel && isMetaChat(item.channel)) return metaWindow(item.window_closes_at, now) !== "closed";
  if (!item.contact_id || !item.window_closes_at) return false;
  return Date.parse(item.window_closes_at) > now;
}

/** Why an item went to a person, in the same words as Comments & messages: no rule or agent
 * code name ("escalation_terms@1: …", "d9.sales_assistant@1: …"), no check codes. */
export function whyText(why: string): string {
  return escalationReason(why);
}

/** A kind chip's number: within what needs a person when that filter is on. */
export function kindCount(counts: Readonly<Record<string, number>>, kind: "" | InboxKind, needsPerson: boolean): number {
  if (!needsPerson) return counts[kind || "all"] ?? 0;
  return (kind ? counts[`${kind}:needs_person`] : counts.needs_person) ?? 0;
}

/** The "needs a person" chip's number: within the chosen kind, if one is chosen. */
export function needsPersonCount(counts: Readonly<Record<string, number>>, kind: "" | InboxKind): number {
  return (kind ? counts[`${kind}:needs_person`] : counts.needs_person) ?? 0;
}

/** A long message's first lines, and the rest to show on request ("" when it is short). */
export function splitLong(text: string, chars = 600, lines = 6): { head: string; rest: string } {
  const byLines = text.split("\n").slice(0, lines).join("\n");
  let cut = Math.min(byLines.length, chars);
  if (cut >= text.length) return { head: text, rest: "" };
  // End the first part at a space or line break when there is one near the cut.
  const space = Math.max(text.lastIndexOf(" ", cut), text.lastIndexOf("\n", cut));
  if (space > cut * 0.6) cut = space;
  return { head: text.slice(0, cut).trimEnd(), rest: text.slice(cut).trimStart() };
}

/** The body to print under a title: nothing when it only repeats the title (a community
 * thread whose text is its title, or starts with it and adds nothing). */
export function bodyAfterTitle(title: string | null | undefined, text: string): string {
  if (!title) return text;
  const norm = (s: string) => s.replace(/\s+/g, " ").trim().replace(/[.…!?\s]+$/, "").toLowerCase();
  const t = norm(title);
  const b = norm(text);
  if (!b || b === t) return "";
  return text;
}

/** A reply's own words and why it was not sent, when the newest reply (replies come newest
 * first) failed. The inbox shows the reason and puts the words back in the box. */
export function lastNotSent(
  replies: readonly { status: string; text: string; reason?: string | null; requested_by?: string | null }[],
): { text: string; reason: string | null; requestedBy: string | null } | null {
  const newest = replies[0];
  if (!newest || newest.status !== "failed") return null;
  return { text: newest.text, reason: newest.reason?.trim() || null, requestedBy: newest.requested_by ?? null };
}

/**
 * The inbox's line about a reply that was not sent. "Your" only for the reader's own reply
 * (W2-10); when no reply may go to the customer at all, the reason is already said once above,
 * so it is not repeated (W2-8) and the reply is not offered again.
 */
export function notSentText(
  reply: { reason: string | null; requestedBy: string | null } | null,
  meId: string,
  blocked: boolean,
): string {
  const whose = reply && reply.requestedBy === meId ? "Your last reply" : "The last reply";
  if (blocked) return `${whose} was not sent, for the reason above.`;
  if (!reply?.reason) return `${whose} was not sent: see why on its own page, or write it again.`;
  return `${whose} was not sent. ${reply.reason.replace(/\.?$/, ".")} It is back in the box: change it or send it again.`;
}

/** Why a rule sent the item to a person, only while it still needs one: an item put back to
 * new keeps its old reason in the API but is badged New, so the line would contradict it. */
export function personReason(urgency: string, why: string | null | undefined): string | null {
  return urgency === "needs_person" && why ? whyText(why) : null;
}
