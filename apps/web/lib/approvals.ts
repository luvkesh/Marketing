import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { AD_WAITING_TEXT } from "./ad-approvals";
import { channelName } from "./inbox";
import { formatMinor } from "./money";
import { words } from "./names";
import { can, type Rights, whoCan, type WhoCanContext } from "./roles";
import { agentName } from "./workforce";
import { dateTimeIn } from "./when";

export type Approval = components["schemas"]["ApprovalOut"];
export type ApprovalStatus = Approval["status"];

export const APPROVAL_STATUSES: readonly ApprovalStatus[] = ["pending", "approved", "rejected", "expired", "void"];

export const STATUS_LABEL: Record<ApprovalStatus, string> = {
  pending: "Waiting",
  approved: "Approved",
  rejected: "Rejected",
  expired: "Expired",
  void: "No longer valid",
};

export const STATUS_TONE: Record<ApprovalStatus, Tone> = {
  pending: "warning",
  approved: "success",
  rejected: "danger",
  expired: "neutral",
  void: "neutral",
};

/** The status tab from the query string; anything unknown shows what is waiting. */
export function statusFrom(value: string | string[] | undefined): ApprovalStatus {
  const v = Array.isArray(value) ? value[0] : value;
  return APPROVAL_STATUSES.find((s) => s === v) ?? "pending";
}

/** "content.publish" → "Content publish". */
export function actionLabel(actionType: string): string {
  const words = actionType.replaceAll(".", " ").replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Agents are named by definition and version ("d6.channel_specialist@1" → "Channel specialist (AI, version 1)"). */
export function requesterLabel(type: string, ref: string, meId?: string): string {
  if (type !== "agent") return meId !== undefined && ref === meId ? "You" : "A person";
  const [id, version] = ref.split("@");
  return version ? `${agentName(id!)} (AI, version ${version})` : `${agentName(ref)} (AI)`;
}

/** Time left to decide, in the largest whole unit. */
export function timeLeft(expiresAt: string, now: Date): string {
  const minutes = Math.floor((new Date(expiresAt).getTime() - now.getTime()) / 60_000);
  if (minutes <= 0) return "Expired";
  const [n, unit] =
    minutes >= 48 * 60
      ? [Math.floor(minutes / 1440), "day"]
      : minutes >= 60
        ? [Math.floor(minutes / 60), "hour"]
        : [minutes, "minute"];
  return `Expires in ${n} ${unit}${n === 1 ? "" : "s"}`;
}

/** Plain names for the keys that requests carry (the API's payload and target keys). */
const CONTENT_LABEL: Record<string, string> = {
  text: "Text",
  caption: "Caption",
  title: "Title",
  description: "Description",
  body: "Body",
  header: "Header",
  footer: "Footer",
  buttons: "Buttons",
  tags: "Tags",
  hashtags: "Hashtags",
  link: "Link",
  url: "Page address",
  urls: "Page addresses",
  subject: "Subject line",
  subject_b: "Second subject line (tested against the first)",
  preheader: "Preheader",
  from_address: "Sent from",
  recipients: "People it goes to",
  held_for_stop: "May have asked to stop",
  audience_tags: "Audience tags",
  send_at: "Sends at",
  send_until: "Sends until",
  template_name: "Template",
  language: "Language",
  category: "Category",
  platform: "Platform",
  display_name: "Account name",
  format: "Format",
  structured_data: "Data for search engines",
  llms_txt: "Page list for AI search (llms.txt)",
  realm: "Live or demo",
  spend: "Spend",
  posts: "Posts",
};

/** Keys that only point at records (ids, platform references, fingerprints): not content to read. */
export const isReferenceKey = (key: string): boolean =>
  /(^|_)(id|ids|ref|refs|hash|key)$/.test(key);

/** The label for a content key: a known name, or the key in words ("audience_tags" → "Audience tags"). */
export const contentLabel = (key: string): string => CONTENT_LABEL[key] ?? words(key);

/** "simulated_google_business" → "Google (your business listing), simulated". */
export function platformName(platform: string): string {
  const real = platform.replace(/^simulated_/, "");
  const name = channelName(real);
  return real === platform ? name : `${name} (simulated)`;
}

/** The codes a review carries, in words (lib/reviews.ts flags). */
const FLAG_WORDS: Record<string, string> = {
  complaint: "Complaint",
  urgent: "Needs a person",
  needs_reply: "Waiting for a reply",
};

/** A WhatsApp template's category in words (Meta's MARKETING, UTILITY, AUTHENTICATION). */
const CATEGORY_WORDS: Record<string, string> = {
  MARKETING: "Marketing",
  UTILITY: "Service update (utility)",
  AUTHENTICATION: "Sign-in code (authentication)",
};

const dayFormat = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });
const day = (iso: string) => dayFormat.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));

function languageName(code: string): string {
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(code.replace("_", "-")) ?? code;
  } catch {
    return code;
  }
}

/** A spend limit as the API sends it ({currency, total_minor, first_day, last_day}). */
function spendText(value: Record<string, unknown>): string | null {
  const { currency, total_minor: total, first_day: first, last_day: last, time_zone: zone } = value;
  if (typeof currency !== "string" || typeof total !== "number") return null;
  // The budgets count days in this zone (W2-11): said, so a UTC day is not read as the page's own.
  const days = typeof zone === "string" && zone ? `, days in ${zone}` : "";
  const period = typeof first === "string" && typeof last === "string" ? ` (${day(first)} to ${day(last)}${days})` : "";
  return `At most ${formatMinor(total, currency)}${period}`;
}

/** "simulated_facebook" → "Facebook (simulated account)"; otherwise the channel's own name. */
export function platformWords(platform: string): string {
  const simulated = /^simulated_(.+)$/.exec(platform);
  return simulated ? `${channelName(simulated[1]!)} (simulated account)` : channelName(platform);
}

/** Text as a person reads it: HTML tags dropped, blank lines kept to one. */
function plainText(value: string): string {
  if (!/<\/?[a-z][^>]*>/i.test(value)) return value;
  return value
    .replace(/<(br|\/p|\/li|\/h\d)\s*\/?>/gi, "\n")
    .replace(/<[^>]+>/g, "")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/[ \t]+/g, " ")
    .replace(/\n\s*\n+/g, "\n")
    .trim();
}

/** Keys whose list is pictures: counted, never printed as records. */
const PICTURE_KEYS = new Set(["media", "images", "asset_version_ids"]);

/** Keys that are machine data for search engines or crawlers, kept under the request's details. */
export const TECHNICAL_KEYS = new Set(["structured_data", "json_ld", "llms_txt"]);

function contentValue(key: string, value: unknown, timeZone: string): string {
  if (key === "platform" && typeof value === "string") return platformName(value);
  if (key === "category" && typeof value === "string") return CATEGORY_WORDS[value] ?? value;
  if (key === "language" && typeof value === "string") return languageName(value);
  if (key === "rating" && typeof value === "number") return `${value} of 5 stars`;
  if (key === "recipients" && typeof value === "number") return value === 1 ? "1 person" : `${value} people`;
  if (key === "held_for_stop" && typeof value === "number") {
    // W2-2: a message of theirs that may ask to stop waits for a person; no batch goes to them meanwhile.
    return `${value === 1 ? "1 person" : `${value} people`} of them: a message that may ask to stop waits for a person in the Inbox. They are skipped unless someone answers it before their batch goes.`;
  }
  if (key === "flags" && Array.isArray(value)) {
    return value.length ? value.map((f) => FLAG_WORDS[String(f)] ?? String(f)).join(", ") : "None";
  }
  if (key === "audience_tags" && Array.isArray(value) && value.length === 0) return "Everyone who agreed to hear from you";
  if ((key === "send_until" || key === "send_at") && typeof value === "string" && /^\d{4}-\d{2}-\d{2}/.test(value)) {
    // A bare date is a UTC day (a broadcast's last sending day); a time is shown with its
    // date and time in the business's zone (t4-02: 21:30 UTC is 03:00 IST the next day).
    return /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${day(value)} (UTC)` : dateTimeIn(value, timeZone);
  }
  if (key === "spend" && value && typeof value === "object" && !Array.isArray(value)) {
    const text = spendText(value as Record<string, unknown>);
    if (text) return text;
  }
  if (typeof value === "string") {
    if (key === "format") return words(value);
    return plainText(value);
  }
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return String(value);
  if (Array.isArray(value)) {
    if (PICTURE_KEYS.has(key)) {
      return value.length === 0 ? "No pictures" : value.length === 1 ? "1 picture" : `${value.length} pictures`;
    }
    if (value.length === 0) return "None";
    if (value.every((v) => typeof v === "string" || typeof v === "number")) return value.join(", ");
    return `${value.length} ${value.length === 1 ? "item" : "items"}`;
  }
  if (value === null || value === undefined) return "None";
  return JSON.stringify(value, null, 2);
}

/** Keys shown under "Details" for support, not as content to read (a time zone, a realm). */
const DETAIL_KEYS: ReadonlySet<string> = new Set(["realm", "data_realm"]);

const isPlainObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Groups of fields opened into their own fields (a post's copy, a page's fields). */
const GROUP_KEYS = new Set(["copy", "fields", "content"]);

/**
  * The content to approve as label/value pairs, in plain names: text as written (HTML tags
  * dropped), lists joined, pictures counted, and a group of fields (a post's copy, a page's
  * fields) opened into its own fields, codes in words, each pair once. References (ids,
  * fingerprints) and machine data for search engines are left out here: `referenceEntries`
  * and `technicalEntries` list them. A request's payload and target are read one at a time;
  * a page that shows both passes them through `uniqueEntries`, so each pair is shown once.
  */
export function contentEntries(payload: Record<string, unknown>, timeZone = "UTC"): [string, string][] {
  return uniqueEntries(
    Object.entries(payload)
      .filter(([key]) => !isReferenceKey(key) && !TECHNICAL_KEYS.has(key) && !DETAIL_KEYS.has(key))
      .flatMap(([key, value]): [string, string][] =>
        GROUP_KEYS.has(key) && isPlainObject(value)
          ? contentEntries(value, timeZone)
          : [[contentLabel(key), contentValue(key, value, timeZone)]],
      ),
  );
}

/** Each pair once: a request's payload and target often both name the platform (v1-N07). */
export function uniqueEntries(entries: readonly [string, string][]): [string, string][] {
  const seen = new Set<string>();
  return entries.filter(([label, value]) => {
    const key = `${label}\u0000${value}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/** Machine data a request carries (data for search engines, crawler files), for its details. */
export function technicalEntries(...parts: Record<string, unknown>[]): [string, string][] {
  const out: [string, string][] = [];
  const walk = (part: Record<string, unknown>) => {
    for (const [key, value] of Object.entries(part)) {
      if (TECHNICAL_KEYS.has(key)) out.push([contentLabel(key), value === false ? "Not included" : "Included"]);
      else if (GROUP_KEYS.has(key) && isPlainObject(value)) walk(value);
    }
  };
  parts.forEach(walk);
  return out;
}

/** Whether a request is about demo (simulated) data: its realm, or a simulated account. */
export function isDemoRequest(request: { payload: Record<string, unknown>; target_ref: Record<string, unknown> }): boolean {
  const all = { ...request.target_ref, ...request.payload };
  if (all.realm === "demo" || all.data_realm === "demo") return true;
  return typeof all.platform === "string" && all.platform.startsWith("simulated_");
}

/** "publication_id" → "Publication reference"; "review_ref" → "Review on the platform";
 * "content_hash" → "Content check code". */
function referenceLabel(key: string): string {
  if (/(^|_)hash$/.test(key)) return `${words(key.replace(/_?hash$/, "") || "content")} check code`;
  if (/(^|_)(ref|refs)$/.test(key)) {
    const base = key.replace(/_?(ref|refs)$/, "");
    return base ? `${words(base)} on the platform` : "Platform reference";
  }
  const base = key.replace(/_?(id|ids|key)$/, "");
  return base ? `${words(base)} reference` : "Reference";
}

/** Where the item a request acts on lives, to open it from the request: the comment or
 * message a reply answers, the review, the broadcast. Null when there is no such page. */
export function requestLink(
  base: string,
  request: { action_type: string; payload: Record<string, unknown>; target_ref: Record<string, unknown> },
): { href: string; label: string } | null {
  const ref = (k: string) => {
    const v = request.target_ref[k] ?? request.payload[k];
    return typeof v === "string" ? v : null;
  };
  const comment = ref("comment_id");
  if ((request.action_type === "community.reply" || request.action_type === "whatsapp.reply") && comment) {
    return {
      href: `${base}/community#comment-${comment}`,
      label: request.action_type === "whatsapp.reply" ? "Open the message it answers" : "Open the comment it answers",
    };
  }
  const review = ref("review_id");
  if (request.action_type === "community.review_reply" && review) {
    return { href: `${base}/reviews#review-${review}`, label: "Open the review it answers" };
  }
  const broadcast = ref("whatsapp_broadcast_id");
  if (request.action_type === "whatsapp.broadcast" && broadcast) {
    return { href: `${base}/whatsapp/broadcasts/${broadcast}`, label: "Open the broadcast" };
  }
  return null;
}

/** The label of a decision's note: a withdrawal's or a rejection's reason, not "Comment". */
export function commentLabel(a: Parameters<typeof withdrawn>[0]): string {
  if (withdrawn(a)) return "Why it was withdrawn";
  if (a.status === "rejected") return "Why it was rejected";
  return "Note";
}

/** The references a request carries, for the details a support person may ask for. */
export function referenceEntries(...parts: Record<string, unknown>[]): [string, string][] {
  // The same record named in the content and in the target is listed once.
  return uniqueEntries(
    parts.flatMap((part) =>
      Object.entries(part)
        .filter(([key]) => isReferenceKey(key))
        .map(([key, value]): [string, string] => [
          referenceLabel(key),
          typeof value === "string" ? value : Array.isArray(value) ? value.join(", ") : JSON.stringify(value),
        ]),
    ),
  );
}

/** Why a request waits, in plain words, from the gateway's reason code (mos.governance.gateway). */
export function reasonText(reason: { code: string; message: string }): string {
  if (reason.code.startsWith("rule:")) return `One of your rules asks for a yes: ${reason.message}`;
  switch (reason.code) {
    case "approval_required":
      return "Your autonomy setting asks a person to approve this before it goes ahead.";
    case "prepare_only":
      return "Your autonomy setting lets the AI only prepare this. A person starts it.";
    case "advisory_only":
      return "Your autonomy setting lets the AI only suggest this. A person decides what to do with it.";
    case "level_too_low":
      return "Your autonomy setting does not let the AI do this alone.";
    case "not_routine":
      return "This is not a routine action, so the AI does not do it alone.";
    case "first_spend":
      return "The first spend on a new ad account or WhatsApp number is approved by a person.";
    case "over_soft_budget":
      return "It goes past one of your soft budget limits, so a person approves it.";
    case "paused":
      return "Paused: nothing new starts here until the pause is lifted.";
    case "organization_suspended":
      return "The platform operator has suspended this organization, so nothing new starts.";
    case "missing_permission":
      return "Your role does not allow this.";
    case "integration_not_connected":
      return "The account it needs is not connected.";
    case "integration_token_expired":
      return "The account it needs must be signed in again.";
    case "integration_scope_missing":
      return "The connected account does not allow this. Connect it again with the needed rights.";
    default:
      return reason.message.charAt(0).toUpperCase() + reason.message.slice(1);
  }
}

/**
 * "approvals.decide" → "Your Super Admin, admins and approvers": the built-in roles that hold
 * it and the business's own roles that do (lib/roles.ts `whoCan`).
 */
export function whoMayDecide(permission: string, context: WhoCanContext = {}): string {
  return whoCan(permission, context);
}

/** A waiting request as far as deciding it goes. */
type Decidable = {
  required_permission: string;
  you_may_self_approve?: boolean;
  action_request: { requester_type: string; requester_ref: string };
};

/**
 * The waiting requests this person may decide: those whose permission they hold, not their
 * own (creator is not the final reviewer) unless the API says they may approve it themselves
 * as the only approver (ADR-030). The top bar and Home count these, so both say the same.
 */
export function decidableBy<T extends Decidable>(approvals: readonly T[], meId: string, rights: Rights): T[] {
  return approvals.filter((a) =>
    ownRequest(a.action_request, meId) ? a.you_may_self_approve === true : can(rights, a.required_permission),
  );
}

/** Whether a person may decide anything that waits: requests, statements or Studio drafts. */
export function decidesAnything(rights: Rights): boolean {
  return ["approvals.decide", "claims.approve", "content.approve"].some((p) => can(rights, p));
}

/** A team member as the API lists them, for naming who asked. */
type Member = { user_id: string; name?: string | null; email: string };

/** Who asked: "You", a team member's name (or email), an AI team member, or "A person" when unknown. */
export function askedBy(
  request: { requester_type: string; requester_ref: string },
  meId: string,
  members: readonly Member[],
): string {
  if (request.requester_type !== "agent" && request.requester_ref !== meId) {
    const asker = members.find((m) => m.user_id === request.requester_ref);
    if (asker) return asker.name?.trim() || asker.email;
  }
  return requesterLabel(request.requester_type, request.requester_ref, meId);
}

/** A person's name for a decision row: "you", a team member's name (or email), or "a person". */
export function personName(userId: string, meId: string, members: readonly Member[]): string {
  if (userId === meId) return "you";
  const found = members.find((m) => m.user_id === userId);
  return found ? found.name?.trim() || found.email : "a person";
}

/** Whether the person who asked turned their own request down: they withdrew it. */
export function withdrawn(a: {
  status: string;
  decided_by?: string | null;
  action_request: { requester_type: string; requester_ref: string };
}): boolean {
  return (
    a.status === "rejected" &&
    a.action_request.requester_type === "user" &&
    a.decided_by != null &&
    a.decided_by === a.action_request.requester_ref
  );
}

/**
 * The badge on a request: a withdrawn request says so in a neutral tone, not "Rejected" in
 * red (it sits under Rejected, as the API files it there).
 */
export function statusBadge(a: Parameters<typeof withdrawn>[0] & { status: ApprovalStatus }): { label: string; tone: Tone } {
  if (withdrawn(a)) return { label: "Withdrawn", tone: "neutral" };
  return { label: STATUS_LABEL[a.status], tone: STATUS_TONE[a.status] };
}

/** The heading over a request's content: what is being approved, or what was asked for once closed. */
export function contentHeading(status: ApprovalStatus): string {
  return status === "pending" ? "What you are approving" : "What was asked for";
}

/** The label of the row that says how a request closed. */
export function closedLabel(a: Parameters<typeof withdrawn>[0]): string {
  if (withdrawn(a)) return "Withdrawn";
  if (a.status === "approved") return "Approved";
  if (a.status === "rejected") return "Rejected";
  if (a.status === "expired") return "Expired";
  return "Closed";
}

/** "on 22 Dec, 5:56 pm, by Asha": when a request closed and, if a person closed it, who. */
export function closedText(
  a: Parameters<typeof withdrawn>[0] & { decided_at: string },
  when: (iso: string) => string,
  meId: string,
  members: readonly Member[],
): string {
  const by = a.decided_by ? `, by ${personName(a.decided_by, meId, members)}` : "";
  return `${when(a.decided_at)}${by}`;
}

/** The single request page's line under its title, by status. */
export function requestSummary(status: ApprovalStatus, byPerson: boolean, isWithdrawn: boolean, own = false): string {
  // The asker's own request is not "from your team" (t4-12).
  const from = own ? "One request of yours" : `One request from ${byPerson ? "your team" : "your AI team"}`;
  if (status === "pending") return `${from}. It goes ahead only with a yes.`;
  if (status === "expired") return `${from}. It expired before anyone decided.`;
  if (status === "void") return `${from}. It is no longer valid: what it would do changed, so it must ask again.`;
  if (isWithdrawn) return `${from}, withdrawn by the person who asked.`;
  return `${from}, already decided.`;
}

/** The browser tab's name for one request's page: "Change a website page · Approval". */
export function approvalTabTitle(action: string): string {
  return `${action} · Approval`;
}

/** Codes that mean the request is no longer waiting: the list is read again to show it. */
export const CLOSED_CODES: readonly string[] = ["already_decided", "approval_expired", "approval_void"];

/**
 * Said after a decision found the request already closed (?closed=): above the list, or on
 * the one request's page (`page: "request"`), which then shows who decided it and when. It
 * may have been the same person on another tab or device, so it does not say "someone else".
 */
export function closedMessage(value: string | string[] | undefined, page: "list" | "request" = "list"): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  if (v === "already_decided")
    return page === "request"
      ? "This request was already decided, maybe on another tab or device, so your decision was not sent. Below is who decided it and when."
      : "That request was already decided, maybe on another tab or device. The list now shows where each request stands.";
  if (v === "approval_expired") return "That request expired before your decision. The action needs a new request.";
  if (v === "approval_void")
    return "That request is no longer valid, because what it would do changed. The action needs a new request.";
  return null;
}

/** When approving several at once fails on one, name it, and say that nothing was approved. */
export function togetherProblem(message: string, label: string | null): string {
  const which = label ? `The problem is “${label}”. ` : "";
  return `${which}${message} Nothing was approved. Untick it and try again.`;
}

/** The first words of a request's content, to tell requests of the same kind apart. */
export function requestExcerpt(payload: Record<string, unknown>, most = 48): string | null {
  for (const key of ["title", "subject", "caption", "text", "body", "description"]) {
    const value = payload[key];
    if (typeof value === "string" && value.trim()) {
      const line = value.split(/\s+/).filter(Boolean).join(" ");
      return line.length <= most ? line : `${line.slice(0, most - 1).trimEnd()}…`;
    }
  }
  return null;
}

/**
 * How a pause bears on what was just approved (lib/pauses `pauseState`): "all" when the brand
 * or more is paused, "some" when only parts of it are, "none" when nothing is.
 */
export type PauseCover = "none" | "some" | "all";

/** `pauseState(...)` → what an approval message must say about pauses. */
export function pauseCover(state: { key: string }): PauseCover {
  if (state.key === "pause.on") return "none";
  return state.key.startsWith("pause.partly") ? "some" : "all";
}

/** The confirmation after a decision (the action redirects with ?decided=). */
export function decidedMessage(value: string | string[] | undefined, pause: PauseCover = "none"): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  // Approved while paused: it does not go ahead now, whatever the approval says.
  const goes = (many: boolean) =>
    pause === "all"
      ? `${many ? "Each goes" : "It goes"} ahead once the pause is lifted.`
      : pause === "some"
        ? `${many ? "Each can" : "It can"} now go ahead exactly as shown, unless a pause covers it: then once that pause is lifted.`
        : `${many ? "Each can" : "It can"} now go ahead exactly as shown.`;
  if (v === "approved") return `Approved. ${goes(false)}`;
  if (v === "rejected") return "Rejected. It will not go ahead.";
  if (v === "withdrawn") return "Withdrawn. It will not go ahead.";
  if (v === "digest-on") return "Done. You will get an email on each day that something waits for you.";
  if (v === "whatsapp-on") return "Done. You will get a WhatsApp message on each day that something waits for you.";
  if (v === "number-saved") return "Your WhatsApp number is saved. Choose a time to turn the daily message on.";
  if (v === "number-removed") return "Your WhatsApp number is removed. No more messages will go to it.";
  const together = /^together-(\d{1,2})$/.exec(v ?? "");
  if (together) {
    const n = Number(together[1]);
    return n === 1 ? `Approved. ${goes(false)}` : `${n} requests approved. ${goes(true)}`;
  }
  return null;
}

export type Outcome = NonNullable<Approval["outcome"]>;

export const OUTCOME_LABEL: Record<Outcome["state"], string> = {
  waiting: "Not yet",
  running: "In progress",
  done: "Done",
  done_unverified: "Sent, not confirmed",
  failed: "Failed",
  unknown: "Not known",
};

/**
 * What became of an approved request, in a sentence. "Done" is said only when the platform
 * confirmed it; sent-but-unconfirmed and not-yet-carried-out are said as such.
 */
export function outcomeText(
  outcome: Outcome,
  when: (iso: string) => string,
  actionType?: string,
): { text: string; tone: Tone } {
  const at = outcome.finished_at ? ` on ${when(outcome.finished_at)}` : "";
  switch (outcome.state) {
    case "waiting":
      // Connecting and disconnecting are carried out when the button is pressed again
      // (mos.integrations.service runs them in that request, not on its own).
      if (actionType === "integration.connect")
        return { text: "Not carried out yet. Press Connect again on Connected accounts to connect it.", tone: "neutral" };
      if (actionType === "integration.revoke")
        return { text: "Not carried out yet. Press Disconnect again on Connected accounts to disconnect it.", tone: "neutral" };
      // An ad launch or decision has no planned time: an approval wakes it at once.
      if (actionType?.startsWith("ads.")) return { text: AD_WAITING_TEXT, tone: "neutral" };
      return {
        text: "Not carried out yet. It goes ahead within moments, or at its planned time if it has one.",
        tone: "neutral",
      };
    case "running":
      return { text: "Being carried out now.", tone: "info" };
    case "done":
      return { text: `Done${at}, and confirmed where it went out.`, tone: "success" };
    case "done_unverified":
      return { text: `Sent${at}, but not confirmed yet. It counts as done only once it is confirmed.`, tone: "warning" };
    case "failed":
      return { text: `It did not go through${at}${outcome.detail ? `: ${failureWords(outcome.detail)}.` : "."}`, tone: "danger" };
    default:
      return { text: `No answer came back${at}, so the result is not known yet. It is being checked.`, tone: "warning" };
  }
}

/** A web address the platform gave for the result, when it gave one. */
export const outcomeLink = (outcome: Outcome): string | null =>
  outcome.platform_ref && /^https:\/\/\S+$/.test(outcome.platform_ref) ? outcome.platform_ref : null;

/** The form that ticked requests join (each card's tick box names it). */
export const TOGETHER_FORM = "approve-together";

/** How many requests one click may approve (mos.governance.approvals.BULK_MAX). */
export const TOGETHER_MAX = 20;

/** The ticked request ids from the form, each once. */
export function tickedApprovals(form: FormData): string[] {
  return [...new Set(form.getAll("approval").filter((v): v is string => typeof v === "string" && v !== ""))];
}

/**
 * The person who asked for an action does not decide it (creator is not the final
 * reviewer), so their own request offers no Approve or Reject. The one exception is a
 * one-person team (ADR-030): when nobody else may approve it, the API says so
 * (`you_may_self_approve`) and the page offers Approve behind a tick.
 */
export function ownRequest(request: { requester_type: string; requester_ref: string }, meId: string): boolean {
  return request.requester_type === "user" && request.requester_ref === meId;
}

/** A rejection needs a reason that is more than spaces (the API refuses it too). */
export const REJECT_REASON_NEEDED = "Write why you are rejecting it.";

/** Withdrawing one's own request needs a reason too. */
export const WITHDRAW_REASON_NEEDED = "Write why you are withdrawing it.";

/** Shown in place of the decision forms on a person's own request. */
export const OWN_REQUEST_NOTE =
  "You asked for this, so someone else on your team approves or rejects it. You can still withdraw it.";

/** The button that lets the person who asked take their own request back. */
export const WITHDRAW_LABEL = "Withdraw my request";

/** The tick a person gives to approve their own request when nobody else can (ADR-030). */
export const SELF_APPROVE_LABEL = "I wrote this myself and I'm the only approver";

/** The same tick on something the person did not write themselves (the AI team drafted it,
 * or the Studio made the brief from their words). */
export const SELF_APPROVE_CHECKED_LABEL = "I checked this and I'm the only approver";

/** Shown above that tick. */
export const SELF_APPROVE_NOTE =
  "You asked for this, and nobody else here can approve it. You can approve it yourself: it is marked as self-approved in the history.";

/** The same note on something the person wrote (a strategy version), not asked for. */
export const SELF_APPROVE_NOTE_WROTE =
  "You wrote this version, and nobody else here can approve it. You can approve it yourself: it is marked as self-approved in the history.";

/** The badge on a request its own asker approved. */
export const SELF_APPROVED_LABEL = "Self-approved";

/** Whether the decision form carries the self-approval tick. */
export function selfApproveTicked(form: FormData): boolean {
  return form.get("self_approve") === "yes";
}

/** Added after "Approved." on a Studio version its own writer approved. */
export const SELF_APPROVED_NOTE = "Self-approved: you were the only one who could approve it.";

/** A waiting request as Home reads it. */
type WaitingRequest = {
  id: string;
  you_may_self_approve?: boolean;
  action_request: { requester_type: string; requester_ref: string; action_type: string; payload: Record<string, unknown> };
};

/** What Home's "Waiting for you" tile counts besides the gateway's requests. */
export interface WaitingExtras {
  /** Studio and planning work from the API (each says whether this person may decide it). */
  decisions?: readonly WaitingDecision[];
  /** Posts that wait for this person to post by hand (only for people who may post). */
  handPosts?: number;
}

/**
 * Home's approvals tile. Someone who may decide sees what waits for their own yes (not their
 * own requests, unless nobody else can approve them), and how many wait for someone else.
 * Studio briefs and versions, strategies and month plans this person may decide, and posts
 * waiting for them to post by hand, count too, so "All clear" means nothing waits. Someone
 * who may not decide requests, with nothing else waiting for them, sees what the team waits
 * on, not "waiting for you".
 */
export function waitingTile<T extends WaitingRequest>(
  waiting: readonly T[],
  canDecide: boolean,
  meId: string | null,
  extras: WaitingExtras = {},
): {
  label: string;
  shown: T[];
  others: number;
  note: string;
  decisions: WaitingDecision[];
  handPosts: number;
  team: number;
  total: number;
} {
  const own = decisionsFor(extras.decisions ?? []);
  const handPosts = extras.handPosts ?? 0;
  const more = own.mine.length + handPosts;
  if (!canDecide && more === 0) {
    return {
      label: "Waiting for approval",
      shown: [...waiting],
      others: own.others,
      note: `${waiting.length === 1 ? "request waits" : "requests wait"} for an approver`,
      decisions: [],
      handPosts: 0,
      team: 0,
      total: waiting.length,
    };
  }
  const shown = canDecide
    ? waiting.filter((a) => meId === null || !ownRequest(a.action_request, meId) || a.you_may_self_approve === true)
    : [];
  const total = shown.length + more;
  const onlyRequests = more === 0;
  return {
    label: "Waiting for you",
    shown,
    others: (canDecide ? waiting.length - shown.length : 0) + own.others,
    note: onlyRequests
      ? `${shown.length === 1 ? "approval waits" : "approvals wait"} for your yes`
      : `${total === 1 ? "thing waits" : "things wait"} for you`,
    decisions: own.mine,
    handPosts,
    team: canDecide ? 0 : waiting.length,
    total,
  };
}

/** Studio and planning work that waits for a person's decision (outside the Action Gateway). */
export type WaitingDecision = components["schemas"]["WaitingDecisionOut"];

const DECISION_KIND: Record<WaitingDecision["kind"], string> = {
  brief: "Brief",
  master_content: "Main version",
  channel_adaptation: "Channel version",
  strategy: "Strategy",
  month_kit: "Month plan",
};

/** "Brief", "Main version 2", "Channel version for Instagram post", "Month plan". */
export function decisionKind(w: WaitingDecision): string {
  const kind = DECISION_KIND[w.kind];
  if (w.kind === "channel_adaptation" && w.channel) {
    return `${kind} for ${platformWords(w.channel)}${w.format ? ` ${words(w.format).toLowerCase()}` : ""}`;
  }
  if ((w.kind === "master_content" || w.kind === "strategy") && w.version && w.version > 1) return `${kind} ${w.version}`;
  return kind;
}

/** What it is about: the topic, headline or title; a month plan's month ("March 2027"). */
export function decisionTitle(w: WaitingDecision): string {
  if (w.kind === "month_kit" && w.month) {
    return new Date(`${w.month}T00:00:00Z`).toLocaleDateString("en-IN", { month: "long", year: "numeric", timeZone: "UTC" });
  }
  return w.title;
}

/** Where it is decided. */
export function decisionHref(w: WaitingDecision, base: string): string {
  switch (w.kind) {
    case "brief":
      return `${base}/studio/briefs/${w.id}`;
    case "master_content":
      return `${base}/studio/content/${w.id}`;
    case "channel_adaptation":
      return `${base}/studio/adaptations/${w.id}`;
    case "strategy":
      return `${base}/strategy#strategy-${w.id}`;
    default:
      return `${base}/calendar/month-plan/${w.id}`;
  }
}

/**
 * The work this person may decide now: never their own, except a one-person team's (ADR-030,
 * which the API decides), and only with the right to decide it. Their own work that waits for
 * someone else is counted apart.
 */
export function decisionsFor(rows: readonly WaitingDecision[]): { mine: WaitingDecision[]; others: number } {
  return {
    mine: rows.filter((w) => w.you_may_decide),
    others: rows.filter((w) => w.yours && !w.you_may_decide).length,
  };
}

/** Home's "Waiting for you" tile, the top bar and Approvals count both kinds together. */
export function waitingCount(requests: number, decisions: number, handPosts = 0): number {
  return requests + decisions + handPosts;
}

/** An account as the integrations list names it. */
type AccountName = { id: string; display_name: string; platform: string };
/** A publication as the publishing list gives it. */
type PublicationWhen = {
  id: string;
  scheduled_at: string;
  status: string;
  published_at?: string | null;
  /** The latest it still goes out; past it, it is held for a new time (the API's late limit). */
  send_by?: string | null;
};

/** What approving a post whose time has passed does (t1-03, t3-01). */
export const LATE_SENDS = "It goes out as soon as you approve.";
export const LATE_HELD = "It will be held for a new time.";

/**
 * Where and when a publishing request goes out, in words: the account's own name in place
 * of its reference, and the planned time, so two requests for the same post can be told apart.
 * With `now`, a post still waiting for this approval whose time has passed says what approving
 * it does; a WhatsApp reply names the time it must be sent by.
 */
export function requestPlace(
  target: Record<string, unknown>,
  accounts: readonly AccountName[],
  publications: readonly PublicationWhen[],
  when: (iso: string) => string,
  now?: Date,
): [string, string][] {
  const out: [string, string][] = [];
  const accountId = target.integration_account_id;
  const account = typeof accountId === "string" ? accounts.find((a) => a.id === accountId) : undefined;
  if (account) out.push(["Account", `${account.display_name} (${platformWords(account.platform)})`]);
  const publicationId = target.publication_id;
  const publication = typeof publicationId === "string" ? publications.find((p) => p.id === publicationId) : undefined;
  // The time this request was asked for (r2-N2); the post's own time when it moved since. An
  // older request that does not name its time shows the post's time as "Now goes out".
  const askedFor = typeof target.scheduled_at === "string" ? target.scheduled_at : null;
  if (askedFor) out.push(["Goes out", when(askedFor)]);
  if (publication && (!askedFor || Date.parse(askedFor) !== Date.parse(publication.scheduled_at))) {
    out.push(["Now goes out", when(publication.scheduled_at)]);
  }
  if (now && publication && publication.status === "awaiting_approval" && Date.parse(publication.scheduled_at) <= now.getTime()) {
    const held = typeof publication.send_by === "string" && Date.parse(publication.send_by) <= now.getTime();
    out.push(["Its time has passed", held ? LATE_HELD : LATE_SENDS]);
  }
  if (typeof target.send_by === "string") {
    out.push(["Must be sent by", `${when(target.send_by)} (24 hours after the customer's last message)`]);
  }
  if (target.resend === RESEND_LOST) out.push(["Why it is asked again", RESEND_WORDS]);
  return out;
}

/** A publish request asked again after a lost answer that the account's read did not find
 * (mos.publishing.engine.RESEND_LOST). */
const RESEND_LOST = "lost_answer_not_found";
const RESEND_WORDS =
  "This is a resend. The first try's answer was lost; we checked the account and the post is not there, so it is asked again before it is sent.";

/** The keys that `requestPlace` puts in words, left out of the target's content (platform too, which the account names). */
export function withoutPlace(target: Record<string, unknown>, placed: boolean): Record<string, unknown> {
  const said = new Set(["scheduled_at", "resend", "send_by", ...(placed ? ["platform"] : [])]);
  return Object.fromEntries(Object.entries(target).filter(([key]) => !said.has(key)));
}

/** Publication states that mean the post is out. */
const OUT = new Set(["published", "posted_by_person"]);

/**
 * What became of an approved request, seen with its publication: an attempt whose answer was
 * lost (or that failed) is said to have been followed by a later try that went out, once the
 * publication is out, rather than "being checked" for ever.
 */
export function outcomeWithPublication(
  outcome: Outcome,
  target: Record<string, unknown>,
  publications: readonly PublicationWhen[],
  when: (iso: string) => string,
  actionType?: string,
): { label: string; text: string; tone: Tone } {
  const id = target.publication_id;
  const publication = typeof id === "string" ? publications.find((p) => p.id === id) : undefined;
  if (publication && OUT.has(publication.status) && (outcome.state === "unknown" || outcome.state === "failed")) {
    const at = publication.published_at ? ` on ${when(publication.published_at)}` : "";
    return {
      label: "Went out later",
      text:
        outcome.state === "unknown"
          ? `No answer came back for this try. The post went out${at}, so nothing more is needed.`
          : `This try did not go through. The post went out on a later try${at}.`,
      tone: "success",
    };
  }
  const plain = outcomeText(outcome, when, actionType);
  return { label: OUTCOME_LABEL[outcome.state], ...plain };
}

/** A platform's refusal in words: a simulated account's test refusal is said as such. */
export function failureWords(detail: string): string {
  if (/^simulated\b/i.test(detail.trim())) {
    return "the simulated account turned it down on purpose, to show what happens when a platform refuses a post";
  }
  return `the platform answered “${detail.trim()}”`;
}
