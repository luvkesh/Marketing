import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { problemState } from "./form";
import { NAV } from "./nav";
import { count } from "@/lib/numbers";

/**
 * The chat assistant (`/assistant` routes, mos.assistant): one person's conversations about
 * one brand. Posting answers at once with a pending reply that a background workflow writes,
 * so the chat polls until no message waits. The assistant never acts: a destination is a page
 * to open, and a proposal runs only when the person confirms it.
 */
export type Conversation = Schemas["ConversationOut"];
export type ConversationDetail = Schemas["ConversationDetailOut"];
export type Message = Schemas["MessageOut"];
export type MessageStatus = Message["status"];
export type Proposal = Schemas["ProposalOut"];
export type Destination = Schemas["DestinationOut"];
export type Dropped = Schemas["DroppedOut"];
export type ProposalResult = Schemas["ResultOut"];

/** A message's length, as the API allows (mos.assistant.api.MAX_TEXT). */
export const MAX_TEXT = 2_000;
/** The page path sent with a message, as the API allows (MAX_PAGE and its pattern). */
const MAX_PAGE = 200;
const PAGE = /^[a-z0-9][a-z0-9/_.-]*$/;

/** First questions for an empty conversation. */
export const SUGGESTIONS: readonly string[] = [
  "How did we do last week?",
  "What needs my approval?",
  "Take me to the content calendar",
  "What does ROAS mean?",
];

export function assistantShortcut(platform: string): string {
  return /mac|iphone|ipad/i.test(platform) ? "⌘J" : "Ctrl J";
}

/** A page path the API accepts: lower-case letters, digits and `/_.-`, no `..`. */
export function safePage(page: string | null | undefined): string | null {
  if (!page || page.length > MAX_PAGE || !PAGE.test(page) || page.split("/").includes("..")) return null;
  return page;
}

/**
 * The page the person is on, under the brand (`budgets`, `website/<site id>/seo`), sent with
 * each message so the assistant knows where they are; the brand page segment alone when the
 * whole path does not fit.
 */
export function pagePath(pathname: string, base: string): string | null {
  if (!pathname.startsWith(`${base}/`)) return null;
  const rest = pathname.slice(base.length + 1).replace(/\/+$/, "");
  return safePage(rest) ?? safePage(rest.split("/")[0]);
}

const DAY = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });

/** A conversation's last day in the list, e.g. "17 Dec 2026" (UTC, so server and browser agree). */
export function conversationDay(iso: string): string {
  return DAY.format(new Date(iso));
}

// --- polling ---------------------------------------------------------------------------------

/**
 * Ask again after 1 s, then a little later each time, at most every 8 s. After `giveUpAfter`
 * the chat says it is taking long and keeps asking, every `slow` ms.
 */
export const POLL = { first: 1_000, factor: 1.5, max: 8_000, giveUpAfter: 180_000, slow: 30_000 } as const;

/**
 * A reply that no turn took up this many minutes after it was asked for is failed by the API
 * (mos.assistant.api.STALE_TURN), so the person can send their message again.
 */
export const STALE_MINUTES = 15;

/** Shown under a reply that is taking long. */
export const STALLED_TEXT = `This is taking longer than usual. If there is still no reply ${STALE_MINUTES} minutes after you sent it, the assistant stops waiting and you can send it again.`;

/** Shown when this deployment has no AI model set up (the API refuses messages then). */
export const AI_NOT_SET_UP = "The AI is not set up here yet, so the assistant cannot answer. Please tell AutoGrow X support.";

export function pollDelay(attempt: number, stalled = false): number {
  if (stalled) return POLL.slow;
  return Math.min(POLL.max, Math.round(POLL.first * POLL.factor ** Math.max(0, attempt)));
}

/** A reply is still being written. */
export function isWaiting(messages: readonly Message[]): boolean {
  return messages.some((m) => m.status === "pending");
}

/** Replies that were pending before and are finished now (to announce them). */
export function finishedSince(before: readonly Message[], after: readonly Message[]): Message[] {
  const pending = new Set(before.filter((m) => m.status === "pending").map((m) => m.id));
  return after.filter((m) => pending.has(m.id) && m.status !== "pending");
}

// --- message states --------------------------------------------------------------------------

export const STATE_LABEL: Record<MessageStatus, string> = {
  sent: "Sent",
  pending: "Writing a reply…",
  answered: "Answered",
  held: "Held back",
  failed: "Could not answer",
};

export const STATE_TONE: Record<MessageStatus, Tone> = {
  sent: "neutral",
  pending: "info",
  answered: "success",
  held: "warning",
  failed: "danger",
};

/** What a screen reader hears when a reply arrives. */
export function announcement(message: Message): string {
  const text = message.text ?? "";
  if (message.status === "answered") return `The assistant answered: ${text}`;
  if (message.status === "held") return `The answer was held back. ${text}`;
  if (message.status === "failed") return `The assistant could not answer. ${text}`;
  return STATE_LABEL[message.status];
}

/** The person's message a failed reply answered, to send again. */
export function questionOf(messages: readonly Message[], reply: Message): string | null {
  return messages.find((m) => m.id === reply.reply_to_id)?.text ?? null;
}

// --- pages -----------------------------------------------------------------------------------

/** Sub-pages the assistant can open, in the menu's plain words. */
const SUB_PAGES: Record<string, string> = {
  "knowledge/facts": "Business facts",
  "knowledge/search": "Search your documents",
  "research/questions": "Research questions",
  "research/search-queries": "Search queries",
  "research/website": "Your website in research",
  "opportunities/suggestions": "Suggested ideas",
  "calendar/plans": "Monthly plans",
  "studio/publishing": "Publishing",
  "website/seo": "Search suggestions",
  "policies/versions": "Rules history",
};

/** A page key's label: a sub-page's own, else its menu label. */
export function pageLabel(key: string): string {
  return SUB_PAGES[key] ?? NAV.find((i) => i.segment === key.split("/")[0])?.label ?? "the page";
}

const RECORD_ID = /^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\d+|(cmo|d\d{1,2})\.[a-z0-9_]+)$/i;

/** The page key of a path such as `website/<site>/seo/<id>` (record ids left out). */
export function keyOfPath(path: string): string {
  const words = path.split("/").filter((s) => s && !RECORD_ID.test(s));
  const two = words.slice(0, 2).join("/");
  return SUB_PAGES[two] ? two : (words[0] ?? "");
}

export interface PageLink {
  href: string;
  label: string;
}

function link(base: string, path: string, label: string): PageLink | null {
  const safe = safePage(path);
  return safe ? { href: `${base}/${safe}`, label } : null;
}

/** Where a reply points: the API's path under the brand (with a record only when it gave one). */
export function destinationLink(base: string, destination: Destination): PageLink | null {
  return link(base, destination.path, pageLabel(destination.key));
}

/** The page that shows what a confirmed request made (none when no page shows it yet). */
export function resultLink(base: string, result: ProposalResult): PageLink | null {
  if (result.path === null) return null;
  return link(base, result.path, pageLabel(keyOfPath(result.path)));
}

/** A setting that needs the second sign-in step: the reply links to its page with `prefill`. */
export function needsStepUp(destination: Destination): boolean {
  return Boolean(destination.prefill);
}

const STEP_UP_ACTION: Record<string, string> = {
  "autonomy.change": "Change how much the AI may do on its own",
  "budget.change": "Make or change a budget",
  "pause.change": "Pause the AI, or start it again",
  "policy.change": "Change the rules",
};

/** What the assistant suggested for a setting, in plain words, for "Show details". */
export function prefillLines(prefill: Destination["prefill"]): string[] {
  if (!prefill) return [];
  const lines: string[] = [];
  const action = typeof prefill.action === "string" ? prefill.action : null;
  if (action) lines.push(STEP_UP_ACTION[action] ?? action);
  if (typeof prefill.level === "number") lines.push(`Suggested level: ${prefill.level} of 5`);
  if (typeof prefill.department === "string") lines.push(`Kind of work: ${prefill.department}`);
  if (typeof prefill.action_type === "string") lines.push(`Action: ${prefill.action_type}`);
  if (prefill.scope === "org") lines.push("For: everything in the organization");
  if (prefill.scope === "brand") lines.push("For: this brand only");
  return lines;
}

// --- proposals -------------------------------------------------------------------------------

export type ProposalState = "waiting" | "expired" | "confirmed" | "failed";

/** `now` is null before the page knows the time (server render): the API decides then. */
export function proposalState(proposal: Proposal, now: number | null): ProposalState {
  if (proposal.status === "confirmed") return "confirmed";
  if (proposal.status === "failed") return "failed";
  if (now !== null && proposal.expires_at && Date.parse(proposal.expires_at) <= now) return "expired";
  return "waiting";
}

/** "12 minutes left to confirm", or null when unknown. */
export function timeLeft(proposal: Proposal, now: number | null): string | null {
  if (now === null || !proposal.expires_at) return null;
  const minutes = Math.ceil((Date.parse(proposal.expires_at) - now) / 60_000);
  if (minutes <= 0) return null;
  return minutes === 1 ? "1 minute left to confirm" : `${minutes} minutes left to confirm`;
}

/**
 * Why a confirmed request was refused, in the app's plain words for the module's code (the
 * same sentences its own page shows), else the API's sentence.
 */
export function failureSentence(proposal: Proposal): string {
  const said = proposal.result_text ?? "This could not be done.";
  if (!proposal.failure) return said;
  return problemState({ code: proposal.failure, title: said, status: 409 }, said).error ?? said;
}

// --- problems --------------------------------------------------------------------------------

const PROBLEMS: Record<string, string> = {
  signed_out: "You were signed out. Sign in again, then send your message.",
  turn_in_progress: "Wait for the answer to your last message, then send the next one.",
  ai_not_set_up: AI_NOT_SET_UP,
  conversation_full: "This conversation is full. Start a new conversation.",
  daily_limit: "You have reached today's message limit. You can ask again tomorrow.",
  validation_failed: `Write a message of up to ${count(MAX_TEXT)} characters.`,
  proposal_used: "This request was already confirmed.",
  proposal_expired: "This request expired. Ask again if you still want it.",
  proposal_not_runnable: "This request cannot be done from the chat any more. Ask again.",
  forbidden: "Your role does not allow this. Ask your Super Admin or an admin.",
  not_found: "This is not available any more. Start a new conversation.",
  person_required: "Only a person can use the assistant.",
};

/** A problem from the assistant routes, in plain words. */
export function problemSentence(code: string | null | undefined, fallback = "That did not work. Try again."): string {
  return (code && PROBLEMS[code]) || fallback;
}

// --- what the checks left out ----------------------------------------------------------------

const DROP_KIND: Record<Dropped["kind"], string> = {
  destination: "A page",
  proposal: "A request",
  source_ref: "A source",
};

const DROP_REASON: Record<string, string> = {
  unknown_page: "is not a page of the app",
  role_cannot_open: "is one your role cannot open",
  page_has_no_record: "does not show single records, so the link opens the page",
  record_id_invalid: "named a record that does not exist, so the link opens the page",
  record_id_not_read: "named a record the AI had not read, so the link opens the page",
  record_required: "needs a record the AI did not name",
  unknown_action: "is not something the assistant may offer",
  invalid_arguments: "had details that did not fit",
  permission_missing: "is something your role cannot do",
  id_not_read: "named a record the AI had not read",
  another_page_given: "pointed to a second page (a reply links to one)",
  not_read: "was not something the AI had read",
};

/** "A request is something your role cannot do." */
export function droppedSentence(item: Dropped): string {
  return `${DROP_KIND[item.kind]} ${DROP_REASON[item.reason] ?? "could not be checked"}.`;
}
