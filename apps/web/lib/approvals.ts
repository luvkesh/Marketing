import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { channelName } from "./inbox";
import { words } from "./names";
import { can, ROLE_PERMISSIONS } from "./roles";
import { agentName } from "./workforce";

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

/** The permission that decides a request (mos.governance.approvals.REQUIRED_PERMISSION). */
export const DECIDE_PERMISSION = "approvals.decide";

/** A scheduled-task kind as the API lists it for this person and brand. */
type KindAccess = { permission: string; can_manage: boolean };

/**
 * Whether this person may approve or turn down requests on this brand. `/me` names only the
 * role, so for a custom role the answer comes from the API: the scheduled-task kinds say,
 * for this person and brand, whether they hold each kind's permission (the approval digest
 * needs `approvals.decide`). A built-in role is read from the matrix. The API checks again.
 */
export function mayDecide(role: string, kinds: readonly KindAccess[]): boolean {
  const told = kinds.filter((k) => k.permission === DECIDE_PERMISSION);
  if (told.length > 0) return told.some((k) => k.can_manage);
  return can(role, DECIDE_PERMISSION);
}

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
  audience_tags: "Audience tags",
  send_at: "Sends at",
  send_until: "Sends until",
  template_name: "Template",
  language: "Language",
  category: "Category",
  platform: "Platform",
  display_name: "Account name",
  realm: "Live or demo",
  spend: "Spend",
  posts: "Posts",
};

/** Keys that only point at records (ids, platform references, fingerprints): not content to read. */
export const isReferenceKey = (key: string): boolean =>
  /(^|_)(id|ids|ref|refs|hash|key)$/.test(key);

/** The label for a content key: a known name, or the key in words ("audience_tags" → "Audience tags"). */
export const contentLabel = (key: string): string => CONTENT_LABEL[key] ?? words(key);

function contentValue(key: string, value: unknown): string {
  if (typeof value === "string") return key === "platform" ? channelName(value) : value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value) && value.every((v) => typeof v === "string" || typeof v === "number")) return value.join(", ");
  return JSON.stringify(value, null, 2);
}

/**
 * The content to approve as label/value pairs, in plain names: text as written, lists joined,
 * anything else as JSON. References (ids, fingerprints) are left out here: `referenceEntries`
 * lists them for support.
 */
export function contentEntries(payload: Record<string, unknown>): [string, string][] {
  return Object.entries(payload)
    .filter(([key]) => !isReferenceKey(key))
    .map(([key, value]) => [contentLabel(key), contentValue(key, value)]);
}

/** "publication_id" → "Publication reference"; "content_hash" → "Content check code". */
function referenceLabel(key: string): string {
  if (/(^|_)hash$/.test(key)) return `${words(key.replace(/_?hash$/, "") || "content")} check code`;
  const base = key.replace(/_?(id|ids|ref|refs|key)$/, "");
  return base ? `${words(base)} reference` : "Reference";
}

/** The references a request carries, for the details a support person may ask for. */
export function referenceEntries(...parts: Record<string, unknown>[]): [string, string][] {
  return parts.flatMap((part) =>
    Object.entries(part)
      .filter(([key]) => isReferenceKey(key))
      .map(([key, value]): [string, string] => [referenceLabel(key), contentValue(key, value)]),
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
    case "level_too_low":
      return "Your autonomy setting does not let the AI do this alone.";
    case "not_routine":
      return "This is not a routine action, so the AI does not do it alone.";
    case "first_spend":
      return "The first spend on a new ad account or WhatsApp number is approved by a person.";
    case "over_soft_budget":
      return "It goes past one of your soft budget limits, so a person approves it.";
    default:
      return reason.message.charAt(0).toUpperCase() + reason.message.slice(1);
  }
}

const ROLE_PLURAL: Record<string, string> = {
  owner: "owners",
  admin: "admins",
  marketer: "marketers",
  approver: "approvers",
  analyst: "analysts",
  viewer: "viewers",
};

/** "approvals.decide" → "Owners, admins and approvers": the built-in roles that hold it. */
export function whoMayDecide(permission: string): string {
  const roles = Object.entries(ROLE_PERMISSIONS)
    .filter(([, rights]) => rights.has(permission))
    .map(([role]) => ROLE_PLURAL[role] ?? role);
  if (roles.length === 0) return "People whose role allows it";
  const text = roles.length === 1 ? roles[0]! : `${roles.slice(0, -1).join(", ")} and ${roles.at(-1)!}`;
  return text.charAt(0).toUpperCase() + text.slice(1);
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
export function requestSummary(status: ApprovalStatus, byPerson: boolean, isWithdrawn: boolean): string {
  const from = `One request from ${byPerson ? "your team" : "your AI team"}`;
  if (status === "pending") return `${from}. It goes ahead only with a yes.`;
  if (status === "expired") return `${from}. It expired before anyone decided.`;
  if (status === "void") return `${from}. It is no longer valid: what it would do changed, so it must ask again.`;
  if (isWithdrawn) return `${from}, withdrawn by the person who asked.`;
  return `${from}, already decided.`;
}

/** Codes that mean the request is no longer waiting: the list is read again to show it. */
export const CLOSED_CODES: readonly string[] = ["already_decided", "approval_expired", "approval_void"];

/** Said above the list after a decision found the request already closed (?closed=). */
export function closedMessage(value: string | string[] | undefined): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  if (v === "already_decided") return "Someone else decided that request first. The list now shows where each request stands.";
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

/** The confirmation after a decision (the action redirects with ?decided=). */
export function decidedMessage(value: string | string[] | undefined): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  if (v === "approved") return "Approved. It can now go ahead exactly as shown.";
  if (v === "rejected") return "Rejected. It will not go ahead.";
  if (v === "withdrawn") return "Withdrawn. It will not go ahead.";
  if (v === "digest-on") return "Done. You will get an email on each day that something waits for you.";
  if (v === "whatsapp-on") return "Done. You will get a WhatsApp message on each day that something waits for you.";
  if (v === "number-saved") return "Your WhatsApp number is saved. Choose a time to turn the daily message on.";
  if (v === "number-removed") return "Your WhatsApp number is removed. No more messages will go to it.";
  const together = /^together-(\d{1,2})$/.exec(v ?? "");
  if (together) {
    const n = Number(together[1]);
    return n === 1
      ? "Approved. It can now go ahead exactly as shown."
      : `${n} requests approved. Each can now go ahead exactly as shown.`;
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
export function outcomeText(outcome: Outcome, when: (iso: string) => string): { text: string; tone: Tone } {
  const at = outcome.finished_at ? ` on ${when(outcome.finished_at)}` : "";
  switch (outcome.state) {
    case "waiting":
      return { text: "Not carried out yet. It goes ahead at its planned time.", tone: "neutral" };
    case "running":
      return { text: "Being carried out now.", tone: "info" };
    case "done":
      return { text: `Done${at}, and confirmed where it went out.`, tone: "success" };
    case "done_unverified":
      return { text: `Sent${at}, but not confirmed yet. It counts as done only once it is confirmed.`, tone: "warning" };
    case "failed":
      return { text: `It did not go through${at}${outcome.detail ? `: ${outcome.detail}` : "."}`, tone: "danger" };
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

/**
 * Home's approvals tile. Someone who may decide sees what waits for their own yes (not their
 * own requests, unless nobody else can approve them), and how many wait for someone else.
 * Someone who may not decide sees what the team waits on, not "waiting for you".
 */
export function waitingTile<T extends WaitingRequest>(
  waiting: readonly T[],
  canDecide: boolean,
  meId: string | null,
): { label: string; shown: T[]; others: number; note: string } {
  if (!canDecide) {
    return {
      label: "Waiting for approval",
      shown: [...waiting],
      others: 0,
      note: `${waiting.length === 1 ? "request waits" : "requests wait"} for an approver`,
    };
  }
  const shown = waiting.filter(
    (a) => meId === null || !ownRequest(a.action_request, meId) || a.you_may_self_approve === true,
  );
  return {
    label: "Waiting for you",
    shown,
    others: waiting.length - shown.length,
    note: `${shown.length === 1 ? "approval waits" : "approvals wait"} for your yes`,
  };
}
