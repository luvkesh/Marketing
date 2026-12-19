import type { Tone } from "@mos/ui";

/** The community inbox (backlog 5.6.1): what each status and category is called. */

export interface CommentLike {
  status: string;
  category?: string | null;
  categorized_by?: string | null;
}

const STATUS: Record<string, { label: string; tone: Tone }> = {
  escalated: { label: "Needs a person", tone: "danger" },
  new: { label: "New", tone: "info" },
  handled: { label: "Handled", tone: "success" },
  dismissed: { label: "Dismissed", tone: "neutral" },
};

export const CATEGORY_LABEL: Record<string, string> = {
  question: "Question",
  praise: "Praise",
  complaint: "Complaint",
  spam: "Spam",
  escalate: "Escalate",
};

const BY: Record<string, string> = { rule: "by a rule", agent: "suggested by the AI", person: "by a person" };

/** Roles that can decide about a comment (the permission community.reply will need). */
export const COMMUNITY_ROLES: readonly string[] = ["owner", "admin", "marketer"];

/** Waiting for someone: shown first and counted on Home. */
export const WAITING: ReadonlySet<string> = new Set(["escalated", "new"]);

export function commentStatus(status: string): { label: string; tone: Tone } {
  return STATUS[status] ?? { label: status, tone: "neutral" };
}

/** "Question, by a person", or null when nobody has categorized it yet. */
export function categoryText(c: CommentLike): string | null {
  if (!c.category) return null;
  const label = CATEGORY_LABEL[c.category] ?? c.category;
  return c.categorized_by ? `${label}, ${BY[c.categorized_by] ?? c.categorized_by}` : label;
}

/** The inbox's filter tabs: waiting first, then everything by status. */
export const FILTERS: readonly { value: string; label: string }[] = [
  { value: "", label: "All" },
  { value: "escalated", label: "Needs a person" },
  { value: "new", label: "New" },
  { value: "handled", label: "Handled" },
  { value: "dismissed", label: "Dismissed" },
];

const REPLY_STATUS: Record<string, { label: string; tone: Tone }> = {
  queued: { label: "Sending", tone: "info" },
  awaiting_approval: { label: "Awaiting approval", tone: "warning" },
  sending: { label: "Sending", tone: "info" },
  sent: { label: "Sent", tone: "success" },
  unknown: { label: "Outcome unknown", tone: "warning" },
  failed: { label: "Not sent", tone: "danger" },
};

export function replyStatus(status: string): { label: string; tone: Tone } {
  return REPLY_STATUS[status] ?? { label: status, tone: "neutral" };
}

/** Replies grouped by the comment they answer, oldest first within each. */
export function repliesByComment<T extends { comment_id: string; created_at: string }>(
  replies: readonly T[],
): Map<string, T[]> {
  const grouped = new Map<string, T[]>();
  for (const r of [...replies].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
    grouped.set(r.comment_id, [...(grouped.get(r.comment_id) ?? []), r]);
  }
  return grouped;
}

/** The community manager's latest request, in one line (backlog 5.6.1 part 2). */
export interface TriageLike {
  status: string;
  comment_ids: readonly string[];
  results: readonly { applied: boolean; category: string; reply: boolean }[];
  reason?: string | null;
}

export const OPEN_TRIAGE: ReadonlySet<string> = new Set(["requested", "analysing"]);

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

export function triageText(t: TriageLike): { text: string; tone: "info" | "danger" | "success" } {
  if (OPEN_TRIAGE.has(t.status)) {
    return { text: `Reading ${plural(t.comment_ids.length, "new comment", "new comments")}.`, tone: "info" };
  }
  if (t.status === "failed") return { text: `Could not sort the comments: ${t.reason ?? "no reason given"}`, tone: "danger" };
  const applied = t.results.filter((r) => r.applied);
  const escalated = applied.filter((r) => r.category === "escalate").length;
  const replies = applied.filter((r) => r.reply).length;
  const skipped = t.results.length - applied.length;
  const parts = [
    `Sorted ${plural(applied.length, "comment", "comments")}`,
    `sent ${escalated} to a person`,
    `suggested ${plural(replies, "reply", "replies")}`,
  ];
  const tail = skipped ? ` ${plural(skipped, "comment was", "comments were")} sorted by people first.` : "";
  return { text: `${parts.join(", ")}.${tail}`, tone: "success" };
}

/** WhatsApp (backlog 6.6.3): a free-form reply goes only inside the customer service
 * window, 24 hours from the customer's newest message, and only to a number the brand has. */
export const WHATSAPP_MAX_REPLY = 4096;

export interface WhatsAppLike {
  channel: string;
  contact_id?: string | null;
  window_closes_at?: string | null;
}

export type ReplyWindow =
  | { kind: "open"; closes: string }
  | { kind: "closed"; closes: string | null }
  | { kind: "no_number" };

/** Null for comments on posts; for a WhatsApp message, whether a reply can go now. */
export function replyWindow(c: WhatsAppLike, now: number): ReplyWindow | null {
  if (c.channel !== "whatsapp") return null;
  if (!c.contact_id) return { kind: "no_number" };
  const closes = c.window_closes_at ?? null;
  if (closes && Date.parse(closes) > now) return { kind: "open", closes };
  return { kind: "closed", closes };
}

/**
 * Why a comment went to a person, without the rule's own name: the API keeps
 * "escalation_terms@1: refund or compensation (refund)" and people read "it is about refund
 * or compensation (it says “refund”)". Other reasons are shown as they are.
 */
export function escalationReason(raw: string): string {
  const rule = /^[a-z0-9_]+@\d+:\s*(.+)$/.exec(raw);
  if (!rule) return raw;
  const words = /^(.*?)\s*\(([^()]+)\)$/.exec(rule[1]!);
  return words ? `it is about ${words[1]} (it says “${words[2]}”)` : rule[1]!;
}
