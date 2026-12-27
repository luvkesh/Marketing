import type { Tone } from "@mos/ui";

/** Google Play accepts replies of at most 350 characters (its Reply to Reviews API). */
export const PLAY_MAX_REPLY = 350;

export const CHANNEL_LABEL: Readonly<Record<string, string>> = {
  google_business: "Google (your business listing)",
  google_play: "Google Play",
  app_store: "App Store",
};

const STATUS: Readonly<Record<string, { label: string; tone: Tone }>> = {
  new: { label: "New", tone: "accent" },
  replied: { label: "Replied", tone: "success" },
  dismissed: { label: "Set aside", tone: "neutral" },
};

const FLAG: Readonly<Record<string, { label: string; tone: Tone }>> = {
  complaint: { label: "Complaint", tone: "danger" },
  urgent: { label: "Needs a person", tone: "warning" },
  needs_reply: { label: "Waiting for a reply", tone: "info" },
};

const REPLY_STATUS: Readonly<Record<string, { label: string; tone: Tone }>> = {
  queued: { label: "Queued", tone: "neutral" },
  awaiting_approval: { label: "Waiting for approval", tone: "warning" },
  sent: { label: "Sent", tone: "success" },
  unknown: { label: "Checking", tone: "warning" },
  failed: { label: "Not sent", tone: "danger" },
};

export const FILTERS: readonly { value: string; label: string }[] = [
  { value: "", label: "All" },
  { value: "needs_reply", label: "Waiting for a reply" },
  { value: "complaint", label: "Complaints" },
  { value: "urgent", label: "Needs a person" },
];

export function channelLabel(channel: string): string {
  return CHANNEL_LABEL[channel] ?? channel;
}

export function reviewStatus(status: string): { label: string; tone: Tone } {
  return STATUS[status] ?? { label: status, tone: "neutral" };
}

export function flagLabel(flag: string): { label: string; tone: Tone } {
  return FLAG[flag] ?? { label: flag, tone: "neutral" };
}

export function reviewReplyStatus(status: string): { label: string; tone: Tone } {
  return REPLY_STATUS[status] ?? { label: status, tone: "neutral" };
}

/** "★★★★☆": the rating as stars, for people; the number stays in the label. */
export function stars(rating: number): string {
  const n = Math.max(0, Math.min(5, Math.round(rating)));
  return "★".repeat(n) + "☆".repeat(5 - n);
}

/** The longest reply the API keeps (``mos.reputation.models.MAX_REPLY``), for channels whose docs give no limit. */
export const MAX_REPLY = 4000;

/** The flags shown on a review: one set aside is no longer waiting for a reply. */
export function shownFlags<F extends string>(flags: readonly F[], status: string): F[] {
  return status === "dismissed" ? flags.filter((f) => f !== "needs_reply") : [...flags];
}

/** The longest reply the channel accepts, or undefined when its docs give none. */
export function maxReply(channel: string): number | undefined {
  return channel === "google_play" ? PLAY_MAX_REPLY : undefined;
}

/** How many reviews one page of /reviews shows. */
export const REVIEWS_PAGE = 200;

/** The /reviews link for a filter and, for older reviews, the review the page starts after. */
export function reviewsHref(base: string, flag: string, before?: { reviewed_at: string; id: string }): string {
  const q = new URLSearchParams();
  if (flag) q.set("flag", flag);
  if (before) {
    q.set("before_at", before.reviewed_at);
    q.set("before_id", before.id);
  }
  const s = q.toString();
  return s ? `${base}/reviews?${s}` : `${base}/reviews`;
}
