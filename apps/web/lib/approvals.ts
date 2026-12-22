import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { channelName } from "./inbox";
import { words } from "./names";
import { can, type Rights, whoCan, type WhoCanContext } from "./roles";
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
 * The content to approve (the payload, then the target) as label/value pairs, in plain names:
 * text as written, lists joined, anything else as JSON, each pair once. References (ids, fingerprints) are left out here: `referenceEntries`
 * lists them for support.
 */
export function contentEntries(...parts: Record<string, unknown>[]): [string, string][] {
  return unique(
    parts.flatMap((part) =>
      Object.entries(part)
        .filter(([key]) => !isReferenceKey(key))
        .map(([key, value]): [string, string] => [contentLabel(key), contentValue(key, value)]),
    ),
  );
}

/** Each pair once: a request's payload and target often both name the platform (v1-N07). */
function unique(entries: [string, string][]): [string, string][] {
  const seen = new Set<string>();
  return entries.filter(([label, value]) => {
    const key = `${label}\u0000${value}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/** "publication_id" → "Publication reference"; "content_hash" → "Content check code". */
function referenceLabel(key: string): string {
  if (/(^|_)hash$/.test(key)) return `${words(key.replace(/_?hash$/, "") || "content")} check code`;
  const base = key.replace(/_?(id|ids|ref|refs|key)$/, "");
  return base ? `${words(base)} reference` : "Reference";
}

/** The references a request carries, for the details a support person may ask for. */
export function referenceEntries(...parts: Record<string, unknown>[]): [string, string][] {
  return unique(
    parts.flatMap((part) =>
      Object.entries(part)
        .filter(([key]) => isReferenceKey(key))
        .map(([key, value]): [string, string] => [referenceLabel(key), contentValue(key, value)]),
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
      // Connecting and disconnecting are carried out when the button is pressed again.
      if (actionType === "integration.connect")
        return { text: "Not carried out yet. Press Connect again on Connected accounts to connect it.", tone: "neutral" };
      if (actionType === "integration.revoke")
        return { text: "Not carried out yet. Press Disconnect again on Connected accounts to disconnect it.", tone: "neutral" };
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

/** Shown in place of the decision forms on a person's own request. */
export const OWN_REQUEST_NOTE = "You asked for this, so someone else on your team approves or rejects it.";

/** The tick a person gives to approve their own request when nobody else can (ADR-030). */
export const SELF_APPROVE_LABEL = "I wrote this myself and I'm the only approver";

/** Shown above that tick. */
export const SELF_APPROVE_NOTE =
  "You asked for this, and nobody else on your team can approve it. You can approve it yourself: it is marked as self-approved in the history.";

/** The badge on a request its own asker approved. */
export const SELF_APPROVED_LABEL = "Self-approved";

/** Whether the decision form carries the self-approval tick. */
export function selfApproveTicked(form: FormData): boolean {
  return form.get("self_approve") === "yes";
}

/** Added after "Approved." on a Studio version its own writer approved. */
export const SELF_APPROVED_NOTE = "Self-approved: you were the only one who could approve it.";
