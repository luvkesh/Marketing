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

const BY: Record<string, string> = { rule: "by a rule", agent: "suggested by an agent", person: "by a person" };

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
