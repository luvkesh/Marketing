/**
 * Paid campaigns (backlog 7.4.1 to 7.4.5): drafted from approved creative on one of the
 * brand's ad accounts, launched through the Action Gateway with the most they can cost
 * held in every budget around them, and changed by decisions (pause, resume, a new
 * budget). Every launch and decision says why, on what data and what it expects of a
 * KPI by when; once its days are over, what happened is filled in from measurement.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { text } from "./form";
import { kpiName } from "./kpi-names";
import { formatMinor, toMinor } from "./money";

export type AdCampaign = Schemas["AdCampaignOut"];
export type AdDecision = Schemas["AdDecisionOut"];
export type AdSpend = Schemas["AdSpendOut"];
export type SpendCheck = Schemas["SpendCheckOut"];
export type DraftBody = Schemas["mos__ads__campaigns__CampaignIn"];
export type DecisionBody = Schemas["DecisionChangeIn"];
type Outcome = Schemas["OutcomeIn"];
type Account = Pick<Schemas["AccountOut"], "id" | "platform" | "status" | "display_name">;
type Connector = Pick<Schemas["ConnectorOut"], "platform" | "actions">;

/** `ads.manage`: draft, launch and decide. */
export const MANAGER_ROLES: readonly string[] = ["owner", "admin", "marketer"];

export const CAMPAIGN_STATUS: Record<AdCampaign["status"], { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  launching: { label: "Launching", tone: "info" },
  active: { label: "Active", tone: "success" },
  paused: { label: "Paused", tone: "warning" },
  ended: { label: "Ended", tone: "neutral" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export const LAUNCH_STATE: Record<NonNullable<AdCampaign["launch_state"]>, string> = {
  queued: "Queued: it is made on the platform next.",
  awaiting_approval: "Waiting for an approval.",
  unknown: "The platform's answer was lost: the ad account is checked before anything is sent again.",
};

/** A day of spend: final once the platform stops correcting it, an estimate until then. */
export const SPEND_KIND: Record<string, { label: string; tone: Tone }> = {
  confirmed: { label: "Final", tone: "success" },
  estimated: { label: "Estimate", tone: "neutral" },
};

export const spendKind = (kind: string): { label: string; tone: Tone } => SPEND_KIND[kind] ?? { label: kind, tone: "neutral" };

export const DECISION_KIND: Record<string, string> = {
  launch: "Launch",
  pause: "Pause",
  resume: "Resume",
  budget_change: "Budget change",
  creative_swap: "Creative change",
  audience_change: "Audience change",
};

export const DECISION_STATUS: Record<string, { label: string; tone: Tone }> = {
  proposed: { label: "Proposed", tone: "neutral" },
  requested: { label: "Running", tone: "info" },
  executed: { label: "Done", tone: "success" },
  evaluated: { label: "Judged", tone: "success" },
  rejected: { label: "Refused", tone: "danger" },
  failed: { label: "Failed", tone: "danger" },
  withdrawn: { label: "Withdrawn", tone: "neutral" },
};

export const decisionStatus = (status: string): { label: string; tone: Tone } =>
  DECISION_STATUS[status] ?? { label: status, tone: "neutral" };

export const DIRECTIONS: { value: Outcome["direction"]; label: string }[] = [
  { value: "decrease", label: "Goes down by" },
  { value: "increase", label: "Goes up by" },
  { value: "at_most", label: "Is at most" },
  { value: "at_least", label: "Is at least" },
];

/** Accounts a campaign can run on: connected, on a platform that makes paid campaigns. */
export function adAccounts<A extends Account>(accounts: A[], connectors: Connector[]): A[] {
  const paid = new Set(connectors.filter((c) => c.actions.includes("ads.create_campaign")).map((c) => c.platform));
  return accounts.filter((a) => a.status === "connected" && paid.has(a.platform));
}

/** "₹2,000.00 a day" or "₹20,000.00 in total". */
export function budgetLine(c: Pick<AdCampaign, "budget_kind" | "budget_minor" | "currency">): string {
  const amount = formatMinor(c.budget_minor, c.currency);
  return c.budget_kind === "daily" ? `${amount} a day` : `${amount} in total`;
}

/** "Cost per click goes down by 20% within 7 days", "Cost per click is at most 85.00 within 7 days". */
export function expectedLine(e: Schemas["OutcomeOut"]): string {
  const kpi = kpiName(e.kpi_key, e.kpi_key.toUpperCase());
  const days = `within ${e.within_days} day${e.within_days === 1 ? "" : "s"}`;
  if (e.direction === "increase" || e.direction === "decrease") {
    return `${kpi} goes ${e.direction === "increase" ? "up" : "down"} by ${e.change_percent ?? "?"}% ${days}`;
  }
  return `${kpi} is ${e.direction === "at_most" ? "at most" : "at least"} ${e.target ?? "?"} ${days}`;
}

interface Observed {
  after?: { value?: string | null; status?: string; reason?: string | null } | null;
  before?: { value?: string | null } | null;
  change_percent?: string | null;
  met?: boolean | null;
  classification?: string;
  reason?: string | null;
}

/** What happened: "0.95 (was 1.20, -20.83%): achieved, calculated" or why it is unavailable. */
export function observedLine(raw: Record<string, unknown> | null | undefined): { text: string; tone: Tone } | null {
  if (!raw) return null;
  const o = raw as Observed;
  if (o.met === null || o.met === undefined || o.after?.value == null) {
    return { text: `Unavailable: ${o.reason ?? o.after?.reason ?? "no numbers"}`, tone: "warning" };
  }
  const was = o.before?.value != null ? ` (was ${o.before.value}${o.change_percent != null ? `, ${signed(o.change_percent)}%` : ""})` : "";
  return {
    text: `${o.after.value}${was}: ${o.met ? "achieved" : "not achieved"}, ${o.classification ?? "calculated"}`,
    tone: o.met ? "success" : "danger",
  };
}

const signed = (v: string): string => (v.startsWith("-") ? v : `+${v}`);

/** "kpi:cpc, spend:…" from a comma or line separated field. */
export function refsOf(raw: string): string[] {
  return [...new Set(raw.split(/[\n,]/).map((r) => r.trim()).filter(Boolean))];
}

/** The decision part of a form: why, on what data and what it expects. */
export function decisionOf(form: FormData, prefix = ""): { rationale: string; data_refs: string[]; expected_outcome: Outcome } | { error: string } {
  const direction = text(form, `${prefix}direction`) as Outcome["direction"];
  const by = text(form, `${prefix}by`).trim();
  const relative = direction === "increase" || direction === "decrease";
  if (relative && !/^\d+$/.test(by)) return { error: "Say by how many percent, as a whole number." };
  if (!relative && !/^-?\d+(\.\d+)?$/.test(by)) return { error: "Give the value it should reach, such as 85.50." };
  const within = Number(text(form, `${prefix}within_days`));
  if (!Number.isInteger(within) || within < 1 || within > 90) return { error: "Give the days, from 1 to 90." };
  return {
    rationale: text(form, `${prefix}rationale`),
    data_refs: refsOf(text(form, `${prefix}data_refs`)),
    expected_outcome: {
      kpi_key: text(form, `${prefix}kpi_key`).trim(),
      direction,
      within_days: within,
      ...(relative ? { change_percent: Number(by) } : { target: by }),
    },
  };
}

/** A decision on a running campaign from the decide form. */
export function decisionBody(form: FormData, currency: string): DecisionBody | { error: string } {
  const kind = text(form, "kind") as DecisionBody["kind"];
  const why = decisionOf(form);
  if ("error" in why) return why;
  const body: DecisionBody = { kind, version: Number(text(form, "version")), ...why };
  if (kind === "budget_change") {
    const minor = toMinor(text(form, "budget"), currency);
    if (minor === null || minor <= 0) return { error: `Write the new budget as an amount in ${currency}, such as 2500.` };
    body.budget_minor = minor;
  }
  return body;
}

/** A draft from the draft form. */
export function draftBody(form: FormData): DraftBody | { error: string } {
  const currency = text(form, "currency").trim().toUpperCase();
  const minor = toMinor(text(form, "budget"), currency);
  if (minor === null || minor <= 0) return { error: `Write the budget as an amount in ${currency}, such as 2000.` };
  const launch = decisionOf(form, "launch_");
  if ("error" in launch) return launch;
  const objective = text(form, "objective").trim();
  const destination = text(form, "destination_url").trim();
  return {
    integration_account_id: text(form, "integration_account_id"),
    adaptation_id: text(form, "adaptation_id"),
    name: text(form, "name").trim(),
    ...(objective ? { objective } : {}),
    hypothesis: text(form, "hypothesis"),
    kpi_key: text(form, "kpi_key").trim(),
    audience: {
      locations: refsOf(text(form, "locations")),
      age_min: Number(text(form, "age_min") || 18),
      age_max: Number(text(form, "age_max") || 65),
      languages: refsOf(text(form, "languages")),
    },
    ...(destination ? { destination_url: destination } : {}),
    budget_kind: text(form, "budget_kind") === "lifetime" ? "lifetime" : "daily",
    budget_minor: minor,
    currency,
    first_day: text(form, "first_day"),
    last_day: text(form, "last_day"),
    launch,
  };
}

/** The decisions a campaign can take now, by its status. */
export function decisionKinds(status: AdCampaign["status"], learning: boolean): DecisionBody["kind"][] {
  if (status === "active") return learning ? ["pause"] : ["pause", "budget_change"];
  if (status === "paused") return learning ? ["resume"] : ["resume", "budget_change"];
  return [];
}

/** Whether the platform still learns (only a pause or a resume until then). */
export const learning = (c: Pick<AdCampaign, "learning_until">, now: Date = new Date()): boolean =>
  c.learning_until !== null && new Date(c.learning_until) > now;

/** "linkedin post: Five hill stations within two hours…" for the creative picker. */
export function creativeLabel(a: { channel: string; format: string; copy: Record<string, string | string[]> }): string {
  const raw = [a.copy.headline, a.copy.text, a.copy.subject].find((v) => typeof v === "string" && v.trim());
  const words = typeof raw === "string" ? raw.trim() : "No text";
  const short = words.length > 60 ? `${words.slice(0, 59)}…` : words;
  return `${a.channel} ${a.format.replaceAll("_", " ")}: ${short}`;
}

/** "₹4,100.00 reported, ₹2,500.00 allowed: ₹1,600.00 over" for a day of an ad account. */
export function spendCheckLine(c: Pick<SpendCheck, "reported_minor" | "allowed_minor" | "over_minor" | "currency">): string {
  const money = (minor: number) => formatMinor(minor, c.currency);
  return `${money(c.reported_minor)} reported, ${money(c.allowed_minor)} allowed: ${money(c.over_minor)} over`;
}

/** The campaigns that spent past what they were allowed, and whether the product reserved for them. */
export function overCampaigns(c: Pick<SpendCheck, "campaigns" | "currency">): string[] {
  return c.campaigns
    .filter((x) => x.over_minor > 0)
    .map(
      (x) =>
        `${x.campaign_ref}: ${formatMinor(x.over_minor, c.currency)} over${x.reserved ? "" : " (made on the platform itself, so nothing was set aside for it here)"}`,
    );
}
