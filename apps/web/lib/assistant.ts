import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { LEVELS } from "./autonomy";
import { problemState } from "./form";
import { kpiName } from "./kpi-names";
import { ACTION_NAMES, actionName, DEPARTMENTS, departmentName } from "./names";
import { NAV } from "./nav";
import { rightLabel } from "./team";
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

/**
 * The assistant's name and role, shown on its floating button, its panel and its page. A
 * name the owner chose (2026-12-29: "“Chief Mo” it’s a name and title in 1"); change
 * it here and in lib/i18n (shell.ask, shell.ask.role, shell.ask.close).
 */
export const ASSISTANT_NAME = "Chief MO";
export const ASSISTANT_ROLE = "your CMO";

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

/**
 * What the assistant suggested for a setting, in plain words, for "Show details". Only values
 * from the app's own lists are shown, by their labels: anything else is left out, so model
 * text never reads as a suggestion the app made.
 */
export function prefillLines(prefill: Destination["prefill"]): string[] {
  if (!prefill) return [];
  const lines: string[] = [];
  const action = typeof prefill.action === "string" ? STEP_UP_ACTION[prefill.action] : undefined;
  if (action) lines.push(action);
  if (typeof prefill.level === "number" && Number.isInteger(prefill.level) && prefill.level >= 1 && prefill.level <= 5) {
    lines.push(`Suggested level: ${prefill.level} of 5`);
  }
  const department = typeof prefill.department === "string" ? DEPARTMENTS[prefill.department] : undefined;
  if (department) lines.push(`Kind of work: ${department.name}`);
  const actionType = typeof prefill.action_type === "string" ? ACTION_NAMES[prefill.action_type] : undefined;
  if (actionType) lines.push(`Action: ${actionType}`);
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
 * What a request will do, as the card shows it. A level change reads in the AI permissions
 * page's own words (the action's or the kind of work's name, the level's name and what it
 * means); everything else is the API's summary, written from the checked arguments.
 */
export function proposalText(proposal: Pick<Proposal, "action" | "args" | "summary">): string {
  if (proposal.action !== "autonomy.set") return proposal.summary;
  const level = LEVELS[Number(proposal.args.level)];
  const action = typeof proposal.args.action_type === "string" ? proposal.args.action_type : null;
  const department = typeof proposal.args.department === "string" ? proposal.args.department : null;
  const what = action ? `“${actionName(action)}”` : department ? `all “${departmentName(department)}” work` : null;
  if (!level || !what) return proposal.summary;
  return `Set ${what} in this brand to “${level.name}”: ${level.description}`;
}

/** Whether a request changes a setting that may need the sign-in code (mos.assistant SETTINGS). */
export const SETTING_ACTIONS: ReadonlySet<string> = new Set(["autonomy.set", "pause.set"]);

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
  proposal_used: "This request was already answered, in another window or tab.",
  proposal_expired: "This request expired. Ask again if you still want it.",
  proposal_not_runnable: "This request cannot be done from the chat any more. Ask again.",
  forbidden: "Your role does not allow this. Ask your Super Admin or an admin.",
  not_found: "This is not available any more. Start a new conversation.",
  person_required: "Only a person can use the assistant.",
  insufficient_user_authentication: "This gives the AI more room, so confirm it's you with your sign-in code, then press Confirm again. Nothing was changed.",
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
  highlight: "A pointer",
};

const DROP_REASON: Record<string, string> = {
  unknown_page: "is not a page of the app",
  role_cannot_open: "is one your role cannot open",
  page_has_no_record: "does not show single records, so the link opens the page",
  record_id_invalid: "named a record that does not exist, so the link opens the page",
  record_id_not_read: "named a record the AI had not read, so the link opens the page",
  record_required: "needs a record the AI did not name",
  unknown_action: "is not something the assistant may offer",
  unknown_entry: "named a calendar entry that is not planned or already has a brief",
  unknown_goal: "named a goal that is not one of your active goals",
  invalid_arguments: "had details that did not fit",
  permission_missing: "is something your role cannot do",
  id_not_read: "named a record the AI had not read",
  another_page_given: "pointed to a second page (a reply links to one)",
  not_on_screen: "named something that is not on your screen",
  not_read: "was not something the AI had read",
  month_passed: "asked for a month that has already passed",
  unknown_task: "named a scheduled task this brand does not have",
  task_active: "was about a scheduled task that is already running",
  task_paused: "was about a scheduled task that is already paused",
  task_removed: "was about a scheduled task that was removed",
  unknown_site: "named a site this brand does not have",
  unknown_source: "named a search report this brand does not have",
};

/** "A request is something your role cannot do." */
export function droppedSentence(item: Dropped): string {
  return `${DROP_KIND[item.kind]} ${DROP_REASON[item.reason] ?? "was left out by the checks"}.`;
}

/**
 * Each request the assistant may pass on (mos.assistant.actions.ACTIONS), as "I can't … for
 * you". A test checks every action has words.
 */
const ACTION_WORDS: Record<string, string> = {
  "research.ask": "ask the research agent",
  "research.keywords": "ask the keyword analyst",
  "research.detect_trends": "look for rising searches",
  "planning.monthly_plan": "ask the planner for a month's plan",
  "opportunities.suggest": "ask the opportunity analyst for ideas",
  "website.seo_suggest": "ask the SEO strategist",
  "schedule.results_report": "set up a results report",
  "schedule.trend_check": "set up a trend check",
  "schedule.ai_search_check": "set up an AI search check",
  "schedule.weekly_review": "set up the weekly review",
  "schedule.research_question": "set up a scheduled research question",
  "schedule.pause": "pause that scheduled task",
  "schedule.resume": "resume that scheduled task",
  "schedule.remove": "remove that scheduled task",
  "team.make_post": "have the AI team make a post",
  "team.make_video": "have the AI video director plan a video",
  "team.ad_review": "have the paid media agent review your ads",
  "team.reply_suggestions": "have the community manager suggest replies",
  "team.trend_scout": "have the trend scout look ahead",
  "team.plan_month": "have your AI team plan the month",
  "team.make_month_posts": "have your AI team make the month's posts",
  "autonomy.set": "change an AI permission level",
  "pause.set": "pause the AI or start it again",
  "autonomy.change": "change how much the AI may do alone",
  "budget.change": "change a budget",
  "pause.change": "pause the AI or start it again",
  "policy.change": "change the rules",
};

/**
 * What the checks left out of a reply that the person must not miss, as sentences shown in
 * the reply itself (never inside "Show details"): a request that was not passed on, so the
 * reply's own words never read as if it had been. Written here, never from model text.
 */
export function leftOutNotices(message: Pick<Message, "dropped">): string[] {
  const lines: string[] = [];
  for (const item of message.dropped) {
    let line: string | null = null;
    if (item.kind === "proposal") {
      const what = ACTION_WORDS[item.key];
      if (item.reason === "permission_missing") {
        line = what
          ? `I can't ${what} for you: your role can't do that. Nothing was asked or changed. An admin can help.`
          : "I left out a request your role can't make. Nothing was asked or changed.";
      } else {
        line = `${what ? `I did not ${what}` : "I left out a request"}: it ${DROP_REASON[item.reason] ?? "did not pass the checks"}. Nothing was asked or changed.`;
      }
    } else if (item.kind === "destination" && item.reason === "role_cannot_open") {
      line = "The page I meant is one your role can't open, so there is no link to it.";
    }
    if (line && !lines.includes(line)) lines.push(line);
  }
  return lines;
}

/** The right a request needs, in the Team page's words ("Change the knowledge library"). */
export function permissionText(permission: string): string {
  const label = rightLabel(permission);
  return label === permission ? "a right your role may not have" : `the right \u201c${label}\u201d`;
}

const SOURCE_KIND: Record<string, string> = {
  kpi: "Result",
  calculation: "A worked-out result",
  observation: "A measured number",
  finding: "A research finding",
  source: "A research source",
  trend: "A rising search",
  fact: "A business fact",
  claim: "An approved claim",
  guideline: "Your brand guidelines",
  document: "A document in your knowledge library",
  audience: "A customer group",
  learning: "A learning",
  report: "A saved report",
  spend: "Ad spend",
  ad_campaign: "An ad campaign",
  scheduled_task: "A scheduled task",
};

/** What an answer rests on (`kpi:ctr@1`, `finding:<id>`), in words, never the raw ref. */
export function sourceLabel(ref: string): string {
  const at = ref.indexOf(":");
  const kind = at > 0 ? ref.slice(0, at) : "";
  if (kind === "kpi") return `Result: ${kpiName(ref.slice(at + 1).split("@")[0] ?? "")}`;
  return SOURCE_KIND[kind] ?? "Something the assistant read";
}

/** Each kind once, in the order first named ("A research finding", "Result: Clicks"). */
export function sourceLabels(refs: readonly string[]): string[] {
  return [...new Set(refs.map(sourceLabel))];
}
