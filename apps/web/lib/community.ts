import type { Tone } from "@mos/ui";

/** The community inbox (backlog 5.6.1): what each status and category is called. */

export interface CommentLike {
  status: string;
  category?: string | null;
  categorized_by?: string | null;
  escalated_because?: string | null;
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

const BY: Record<string, string> = {
  rule: "by a rule",
  agent: "suggested by the AI",
  person: "by a person",
};

/** Waiting for someone: shown first and counted on Home. */
export const WAITING: ReadonlySet<string> = new Set(["escalated", "new"]);

export function commentStatus(status: string): { label: string; tone: Tone } {
  return STATUS[status] ?? { label: status, tone: "neutral" };
}

/** "Question, by a person", or null when nobody has categorized it yet. */
export function categoryText(c: CommentLike): string | null {
  if (!c.category) return null;
  const label = CATEGORY_LABEL[c.category] ?? c.category;
  // The sales assistant's hand-off is decided by its checks in code, not suggested by an AI.
  if (
    c.categorized_by === "agent" &&
    /^[a-z0-9]+\.sales_assistant\b/.test(c.escalated_because ?? "")
  ) {
    return `${label}, by the sales assistant's checks`;
  }
  return c.categorized_by
    ? `${label}, ${BY[c.categorized_by] ?? c.categorized_by}`
    : label;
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
  awaiting_approval: { label: "Waiting for approval", tone: "warning" },
  sending: { label: "Sending", tone: "info" },
  sent: { label: "Sent", tone: "success" },
  unknown: { label: "Outcome unknown", tone: "warning" },
  failed: { label: "Not sent", tone: "danger" },
};

export function replyStatus(status: string): { label: string; tone: Tone } {
  return REPLY_STATUS[status] ?? { label: status, tone: "neutral" };
}

/** Replies grouped by the comment they answer, oldest first within each. */
export function repliesByComment<
  T extends { comment_id: string; created_at: string },
>(replies: readonly T[]): Map<string, T[]> {
  const grouped = new Map<string, T[]>();
  for (const r of [...replies].sort((a, b) =>
    a.created_at.localeCompare(b.created_at),
  )) {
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

export const OPEN_TRIAGE: ReadonlySet<string> = new Set([
  "requested",
  "analysing",
]);

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** Why an AI run failed, without the engine's role ids and error codes: "The community
 * manager could not answer. Escalated to human.marketer (validation_failed)." reads as
 * "The community manager could not answer: its answer was not in the form asked for." */
export function failureReason(reason: string | null | undefined): string {
  const raw = (reason ?? "").trim();
  if (!raw) return "No reason was given.";
  const escalated = /\s*Escalated to [\w.@-]+ \(([a-z_]+)\)\.?\s*$/.exec(raw);
  if (!escalated) return raw;
  const head =
    raw.slice(0, escalated.index).trim().replace(/\.$/, "") ||
    "The AI could not answer";
  const why =
    FAILURE_WORDS[escalated[1]!] ?? "it handed the work back to a person";
  return `${head}: ${why}.`;
}

const FAILURE_WORDS: Record<string, string> = {
  validation_failed: "its answer was not in the form asked for",
  low_confidence: "it was not sure enough",
  policy: "its answer broke one of your rules",
};

export function triageText(t: TriageLike): {
  text: string;
  tone: "info" | "danger" | "success";
} {
  if (OPEN_TRIAGE.has(t.status)) {
    return {
      text: `Reading ${plural(t.comment_ids.length, "new comment", "new comments")}.`,
      tone: "info",
    };
  }
  if (t.status === "failed") {
    return {
      text: `Could not sort the comments. ${failureReason(t.reason)} Nothing was changed: try again later.`,
      tone: "danger",
    };
  }
  const applied = t.results.filter((r) => r.applied);
  const escalated = applied.filter((r) => r.category === "escalate").length;
  const replies = applied.filter((r) => r.reply).length;
  const skipped = t.results.length - applied.length;
  const parts = [
    `Sorted ${plural(applied.length, "comment", "comments")}`,
    `sent ${escalated} to a person`,
    `suggested ${plural(replies, "reply", "replies")}`,
  ];
  const tail = skipped
    ? ` ${plural(skipped, "comment was", "comments were")} sorted by people first.`
    : "";
  return { text: `${parts.join(", ")}.${tail}`, tone: "success" };
}

/** WhatsApp (backlog 6.6.3): a free-form reply goes only inside the customer service
 * window, 24 hours from the customer's newest message, and only to a number the brand has. */
export const WHATSAPP_MAX_REPLY = 4096;

/** The longest reply each platform takes (mos.community.replies.REPLY_LIMITS). */
const COMMENT_REPLY_LIMITS: Readonly<Record<string, number>> = {
  instagram: 2200,
  facebook: 8000,
  linkedin: 1250,
  x: 280,
  youtube: 10000,
  whatsapp: WHATSAPP_MAX_REPLY,
};

/** The reply box's limit for a comment on this channel (the API's own limit: 10,000). */
export function commentReplyLimit(channel: string): number {
  return COMMENT_REPLY_LIMITS[channel] ?? 10000;
}

/** What to do once the 24-hour window has closed, said the same way on every page. A
 * broadcast or template reaches only someone who agreed to hear from the brand, and a Cloud
 * API number cannot be answered from the WhatsApp app. */
export const CLOSED_WINDOW_ADVICE =
  "WhatsApp now takes only an approved template message, and only for a customer who agreed to hear from you. Otherwise wait for them to write again.";

/** Meta shares no number for this customer: nothing can be sent from here. */
export const NO_NUMBER_ADVICE =
  "Meta shares no phone number for this customer, so no reply can go from here. Wait for them to write again from a number.";

/** Why no reply may go to this customer at all (CommentOut.reply_blocked). */
export function replyBlockedText(
  blocked: string | null | undefined,
): string | null {
  if (blocked === "suppressed") {
    return "This number is on your do-not-contact list, so no reply can go to it from here. If they sent STOP by mistake, take it off the list on Contacts, with a note of proof.";
  }
  if (blocked === "opted_out")
    return "This customer asked to stop WhatsApp messages, so no reply can go to them until they agree again.";
  return null;
}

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
  // The sales assistant's hand-off ("d9.sales_assistant@1: Its answer failed the checks
  // (no_answer).") names neither the agent nor the check's code.
  const assistant = /^[a-z0-9]+\.sales_assistant(?:@\d+)?:\s*(.*)$/.exec(raw);
  if (assistant) return assistantReason(assistant[1]!);
  const rule = /^[a-z0-9_]+@\d+:\s*(.+)$/.exec(raw);
  if (!rule) return raw;
  const words = /^(.*?)\s*\(([^()]+)\)$/.exec(rule[1]!);
  return words ? `it is about ${words[1]} (it says “${words[2]}”)` : rule[1]!;
}

/** Why the sales assistant handed a message to a person, without the check codes it
 * keeps for support: "Its answer failed the checks (no_answer)." reads as plain words. */
export function assistantReason(reason: string | null | undefined): string {
  const text = (reason ?? "").trim();
  if (!text)
    return "the sales assistant was not sure of its answer, so it is waiting for you.";
  if (/^Its answer failed the checks/.test(text)) {
    return "the sales assistant's answer did not pass the checks, so it was not sent and the message is waiting for you.";
  }
  // "The assistant was not sure (medium)." and "(product_question)": the code in brackets goes.
  return text.replace(/\s*\([a-z_]+\)\.?$/, ".");
}

/** The WhatsApp sales assistant (backlog S.1.3): what it does at the brand's level, and what
 * it did with one message. */
export interface AssistantLike {
  enabled: boolean;
  ready: boolean;
  products: number;
  level: number;
  waiting: number;
}

export function assistantSummary(a: AssistantLike): {
  text: string;
  tone: "info" | "success" | "warning";
} {
  if (!a.enabled) {
    return {
      text: "Off. Messages to your WhatsApp number wait here for you to answer.",
      tone: "info",
    };
  }
  // It answers from the brand's products: with none active it is given no message at all.
  if (a.products === 0) {
    return {
      text: "On, but idle: there are no active products, so it answers nothing. New messages wait here for you. Add a product, or turn it off.",
      tone: "warning",
    };
  }
  const reading = a.waiting
    ? ` It is reading ${plural(a.waiting, "message", "messages")} now.`
    : "";
  if (a.level <= 1) {
    return {
      text: `On, drafting only. It writes an answer for each new message and you send it.${reading}`,
      tone: "warning",
    };
  }
  if (a.level <= 3) {
    return {
      text: `On, with your approval. It writes each answer and asks you to approve it before it is sent.${reading}`,
      tone: "warning",
    };
  }
  return {
    text: `On. It answers product questions on its own, day and night, and hands the chat to you when it is not sure.${reading}`,
    tone: "success",
  };
}

export interface AssistantAnswerLike {
  comment_id: string;
  status: string;
  answer?: string | null;
  handoff_code?: string | null;
  reason?: string | null;
  reply_id?: string | null;
}

/** The reply the assistant's answer became (``reply_id``), as the replies list has it. */
export interface AssistantReplyLike {
  id: string;
  status: string;
  reason?: string | null;
}

/** The newest answer per message. */
export function answersByComment<T extends AssistantAnswerLike>(
  answers: readonly T[],
): Map<string, T> {
  const found = new Map<string, T>();
  for (const a of answers)
    if (!found.has(a.comment_id)) found.set(a.comment_id, a);
  return found;
}

/** One line on what the assistant did with a message, or null when there is nothing to say.
 * "Answered" only once its reply was sent: ``replied`` means only that the answer was asked
 * of your AI controls, so the line follows the reply's own status (t4-12). */
export function assistantLine(
  a: AssistantAnswerLike,
  replies: readonly AssistantReplyLike[] = [],
): { text: string; tone: Tone } | null {
  const reply = a.reply_id
    ? replies.find((r) => r.id === a.reply_id)
    : undefined;
  switch (a.status) {
    case "requested":
    case "answering":
      return {
        text: "The sales assistant is reading this message.",
        tone: "info",
      };
    case "replied":
      return repliedLine(reply);
    case "skipped":
      // Its answer was written but stopped before it went (a person answered first, the
      // customer wrote again, it was turned off): say so, as the reply shows Failed.
      return a.reply_id
        ? {
            text: `The sales assistant's answer was not sent: ${a.reason ?? "it was no longer needed."}`,
            tone: "info",
          }
        : null;
    case "drafted":
      return {
        text: "The sales assistant drafted an answer for you to send.",
        tone: "accent",
      };
    case "handed_off":
      return {
        text: `The sales assistant handed this to you: ${assistantReason(a.reason)}`,
        tone: "warning",
      };
    case "failed":
      return {
        text: `The sales assistant could not answer: ${a.reason ?? "no reason given"}`,
        tone: "danger",
      };
    default:
      return null;
  }
}

function repliedLine(reply: AssistantReplyLike | undefined): {
  text: string;
  tone: Tone;
} {
  switch (reply?.status) {
    case "sent":
      return {
        text: "The sales assistant answered from your products.",
        tone: "success",
      };
    case "awaiting_approval":
      return {
        text: "The sales assistant wrote an answer that waits for approval. The customer has no answer yet.",
        tone: "warning",
      };
    case "failed":
      return {
        text: `The sales assistant's answer was not sent: ${reply.reason ?? "no reason given"}`,
        tone: "danger",
      };
    case "unknown":
      return {
        text: "The sales assistant's answer may have gone, but WhatsApp has not confirmed it yet.",
        tone: "warning",
      };
    default:
      return {
        text: "The sales assistant wrote an answer. It has not been sent yet.",
        tone: "info",
      };
  }
}

/** The assistant's words to start a person's reply from: its draft, or what it wrote before
 * handing over because it was not sure. Never an answer that failed the checks. */
export function assistantDraft(
  a: AssistantAnswerLike | undefined,
): { text: string; hint: string } | null {
  if (!a?.answer) return null;
  if (a.status === "drafted") {
    return {
      text: a.answer,
      hint: "Drafted by the sales assistant (AI) from your products. Check it, then send: it goes out as you.",
    };
  }
  if (a.status === "handed_off" && a.handoff_code === "not_confident") {
    return {
      text: a.answer,
      hint: "The sales assistant (AI) was not sure about this draft. Check every detail before you send.",
    };
  }
  return null;
}

// --- First Hello (instant replies to comments) ----------------------------------------------

export interface FirstHelloLike {
  enabled: boolean;
  ready: boolean;
  channels: readonly { channel: string; level: number; sends_alone: boolean }[];
  today: {
    replied: number;
    suggested: number;
    handed_off: number;
    skipped: number;
  };
}

/** What First Hello does now, in one line, by the lowest level among the brand's channels:
 * the strictest is what a person must know about. */
export function firstHelloSummary(
  f: FirstHelloLike,
  kind: "comments" | "reviews" = "comments",
): { text: string; tone: "info" | "success" | "warning" } {
  const reviews = kind === "reviews";
  const item = reviews ? "4 and 5 star review" : "comment";
  if (!f.enabled) {
    return {
      text: reviews
        ? "Off. New reviews wait here for you."
        : "Off. New comments wait here for you, or for the Suggest button.",
      tone: "info",
    };
  }
  if (f.channels.length === 0) {
    return {
      text: reviews
        ? "On, but no connected listing or app takes review replies yet."
        : "On, but no connected account takes comment replies yet.",
      tone: "warning",
    };
  }
  const lowest = Math.min(...f.channels.map((c) => c.level));
  const done = f.today.replied
    ? ` ${plural(f.today.replied, "reply", "replies")} in the last 24 hours.`
    : "";
  if (lowest <= 1) {
    return {
      text: `On, suggesting only. It reads each new ${item} at once and writes a reply for you to send.`,
      tone: "warning",
    };
  }
  if (lowest <= 3) {
    return {
      text: `On, with your approval. It reads each new ${item} at once and asks you to approve its replies.${done}`,
      tone: "warning",
    };
  }
  return {
    text: reviews
      ? `On. It thanks happy reviewers on its own, and hands everything else to you.${done}`
      : `On. It thanks people and answers simple questions on its own, and hands everything else to you.${done}`,
    tone: "success",
  };
}

export interface FirstHelloAnswerLike {
  status: "replied" | "suggested" | "handed_off" | "skipped";
  reason?: string | null;
  reply_id?: string | null;
  review_reply_id?: string | null;
}

/** What First Hello did with one comment, for the line under it. A reply it asked for reads
 * "Answered" only once the platform has it (the reply's own status). */
export function firstHelloLine(
  a: FirstHelloAnswerLike,
  replies: readonly AssistantReplyLike[] = [],
  noun: "comment" | "review" = "comment",
): { text: string; tone: Tone } | null {
  const id = a.reply_id ?? a.review_reply_id;
  const reply = id ? replies.find((r) => r.id === id) : undefined;
  switch (a.status) {
    case "replied":
      switch (reply?.status) {
        case "sent":
          return {
            text: `First Hello answered this ${noun}.`,
            tone: "success",
          };
        case "awaiting_approval":
          return {
            text: "First Hello wrote a reply that waits for approval.",
            tone: "warning",
          };
        case "failed":
          return {
            text: `First Hello's reply was not sent: ${reply.reason ?? "no reason given"}`,
            tone: "danger",
          };
        case "unknown":
          return {
            text: "First Hello's reply may have gone, but the platform has not confirmed it yet.",
            tone: "warning",
          };
        default:
          return {
            text: "First Hello wrote a reply. It has not been sent yet.",
            tone: "info",
          };
      }
    case "suggested":
      return {
        text: "First Hello suggested a reply for you to send.",
        tone: "accent",
      };
    case "handed_off":
      return {
        text: `First Hello left this to you: ${a.reason ?? "a person answers."}`,
        tone: "warning",
      };
    case "skipped":
      return id
        ? {
            text: `First Hello's reply was not sent: ${a.reason ?? "it was no longer needed."}`,
            tone: "info",
          }
        : null;
    default:
      return null;
  }
}

export function firstHelloByComment<T extends { comment_id?: string | null }>(
  rows: readonly T[],
): Map<string, T> {
  const out = new Map<string, T>();
  for (const r of rows)
    if (r.comment_id && !out.has(r.comment_id)) out.set(r.comment_id, r);
  return out;
}

/** The newest First Hello answer for each review (rows come newest first). */
export function firstHelloByReview<T extends { review_id?: string | null }>(
  rows: readonly T[],
): Map<string, T> {
  const out = new Map<string, T>();
  for (const r of rows)
    if (r.review_id && !out.has(r.review_id)) out.set(r.review_id, r);
  return out;
}

/** First Hello's words to start a person's reply to a review from: its suggestion (level 1),
 * or a reply it handed over (not sure, or it states something to check). */
export function firstHelloDraft(
  a: (FirstHelloAnswerLike & { answer?: string | null }) | undefined,
): string | undefined {
  if (!a?.answer) return undefined;
  return a.status === "suggested" || a.status === "handed_off"
    ? a.answer
    : undefined;
}

/** Comments & messages: everything, comments only, or private messages only. */
export const COMMENT_KINDS: readonly { value: "" | "comments" | "messages"; label: string }[] = [
  { value: "", label: "All" },
  { value: "comments", label: "Comments" },
  { value: "messages", label: "Private messages" },
];

export function commentKind(value: string | undefined): "" | "comments" | "messages" {
  return COMMENT_KINDS.find((k) => k.value === value)?.value ?? "";
}

/** A link to Comments & messages keeping every filter (status, kind, platform). */
export function communityHref(base: string, filters: { status?: string; kind?: string; platform?: string }): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value);
  const q = query.toString();
  return `${base}/community${q ? `?${q}` : ""}`;
}

/** First Hello's four switches, in plain words (``first-hello/switches``). */
export const SWITCH_LABEL: Readonly<Record<"comments" | "messages", string>> = {
  comments: "Comments",
  messages: "Private messages",
};

/** What one switch does now: a platform's comments without their own switch follow First
 * Hello's; private messages wait until the AI passed its check for them. */
export function switchState(w: { kind: string; enabled: boolean; own: boolean; ready: boolean }): {
  text: string;
  tone: "good" | "warning" | undefined;
} {
  if (!w.ready && !w.enabled) return { text: "Not ready yet: the AI is still being checked for these", tone: "warning" };
  if (w.enabled) return { text: w.own || w.kind === "messages" ? "On" : "On, with First Hello", tone: "good" };
  return { text: "Off", tone: undefined };
}
