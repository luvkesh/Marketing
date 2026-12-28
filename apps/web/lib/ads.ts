/**
 * Paid campaigns (backlog 7.4.1 to 7.4.5): drafted from approved creative on one of the
 * brand's ad accounts, launched through the Action Gateway with the most they can cost
 * held in every budget around them, and changed by decisions (pause, resume, a new
 * budget, new creative for the ad, a new audience). Every launch and decision says why, on
 * what data and what it expects of a KPI by when; once its days are over, what happened is
 * filled in from measurement.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { formatDay } from "./budgets";
import { placement } from "./calendar";
import { text } from "./form";
import { kpiName } from "./kpi-names";
import { CURRENCY_KPIS, formatMetric } from "./metrics";
import { exponent, formatMinor, toMinor } from "./money";
import { placeLabel, placesProblem } from "./places";
import { todayIn } from "./when";

export type AdCampaign = Schemas["AdCampaignOut"];
export type AdDecision = Schemas["AdDecisionOut"];
export type AdSpend = Schemas["AdSpendOut"];
export type SpendCheck = Schemas["SpendCheckOut"];
export type AdGroup = Schemas["AdGroupOut"];
export type Advertisement = Schemas["AdvertisementOut"];
type AudienceIn = Schemas["mos__ads__campaigns__AudienceIn"];

/** Who an ad group reaches, as the API keeps it (the product's own shape). */
export interface Audience {
  locations?: string[];
  age_min?: number;
  age_max?: number;
  genders?: string[];
  languages?: string[];
  interests?: { id: string; name?: string }[];
}
export type DraftBody = Schemas["mos__ads__campaigns__CampaignIn"];
export type DecisionBody = Schemas["DecisionChangeIn"];
type Outcome = Schemas["OutcomeIn"];
type Account = Pick<Schemas["AccountOut"], "id" | "platform" | "status" | "display_name">;
type Connector = Pick<Schemas["ConnectorOut"], "platform" | "actions">;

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
  creative_swap: "Change the creative",
  audience_change: "Change who sees it",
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

/**
 * A number of the outcome in its unit: "₹12.50" for a money KPI in the campaign's currency,
 * the number as written otherwise.
 */
function outcomeNumber(value: string, kpiKey: string | undefined, currency: string | undefined, unit?: string): string {
  const money = unit ? unit === "currency" : kpiKey !== undefined && CURRENCY_KPIS.has(kpiKey);
  return money && currency ? formatMetric(value, "currency", currency) : value;
}

/** "Cost per click goes down by 20% within 7 days", "Cost per click is at most ₹85.00 within 7 days". */
export function expectedLine(e: Schemas["OutcomeOut"], currency?: string): string {
  const kpi = kpiName(e.kpi_key, e.kpi_key.toUpperCase());
  const days = `within ${e.within_days} day${e.within_days === 1 ? "" : "s"}`;
  if (e.direction === "increase" || e.direction === "decrease") {
    return `${kpi} goes ${e.direction === "increase" ? "up" : "down"} by ${e.change_percent ?? "?"}% ${days}`;
  }
  const target = e.target != null ? outcomeNumber(e.target, e.kpi_key, currency) : "?";
  return `${kpi} is ${e.direction === "at_most" ? "at most" : "at least"} ${target} ${days}`;
}

interface Observed {
  kpi_key?: string;
  after?: { value?: string | null; status?: string; reason?: string | null; unit?: string } | null;
  before?: { value?: string | null; unit?: string } | null;
  change_percent?: string | null;
  met?: boolean | null;
  classification?: string;
  reason?: string | null;
}

/**
 * What happened: "₹0.95 (was ₹1.20, -20.83%): achieved, calculated" (money in the campaign's
 * `currency`) or why it is unavailable.
 */
export function observedLine(raw: Record<string, unknown> | null | undefined, currency?: string): { text: string; tone: Tone } | null {
  if (!raw) return null;
  const o = raw as Observed;
  if (o.met === null || o.met === undefined || o.after?.value == null) {
    return { text: `Unavailable: ${o.reason ?? o.after?.reason ?? "no numbers"}`, tone: "warning" };
  }
  const shown = (v: string, unit?: string) => outcomeNumber(v, o.kpi_key, currency, unit);
  const was =
    o.before?.value != null
      ? ` (was ${shown(o.before.value, o.before.unit ?? o.after.unit)}${o.change_percent != null ? `, ${signed(o.change_percent)}%` : ""})`
      : "";
  return {
    text: `${shown(o.after.value, o.after.unit)}${was}: ${o.met ? "achieved" : "not achieved"}, ${o.classification ?? "calculated"}`,
    tone: o.met ? "success" : "danger",
  };
}

const signed = (v: string): string => (v.startsWith("-") ? v : `+${v}`);

/** "kpi:cpc, spend:…" from a comma or line separated field. */
export function refsOf(raw: string): string[] {
  return [...new Set(raw.split(/[\n,]/).map((r) => r.trim()).filter(Boolean))];
}

const REF_WORDS: Record<string, [string, string]> = {
  calculation: ["a saved calculation", "saved calculations"],
  observation: ["a reading from a connected account", "readings from connected accounts"],
  spend: ["a day of ad spend", "days of ad spend"],
  ad_campaign: ["another campaign", "other campaigns"],
};

/**
 * What a decision rests on, in words: "Cost per click, this campaign, 3 days of ad spend".
 * The refs themselves ("kpi:cpc", "ad_campaign:<id>") are how the form and the API name
 * them; ``campaignId`` is the campaign the decision is on.
 */
export function refsLine(refs: readonly string[], campaignId?: string): string {
  const out: string[] = [];
  const counts = new Map<string, number>();
  for (const ref of refs) {
    const at = ref.indexOf(":");
    const kind = at === -1 ? "" : ref.slice(0, at);
    const key = ref.slice(at + 1);
    if (kind === "kpi") out.push(kpiName(key, key.toUpperCase()));
    else if (kind === "ad_campaign" && campaignId && key === campaignId) out.push("this campaign");
    else if (REF_WORDS[kind]) counts.set(kind, (counts.get(kind) ?? 0) + 1);
    else out.push(ref);
  }
  for (const [kind, n] of counts) out.push(n === 1 ? REF_WORDS[kind]![0] : `${n} ${REF_WORDS[kind]![1]}`);
  return [...new Set(out)].join(", ");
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
    const minor = budgetAmount(text(form, "budget"), currency, `Write the new budget as an amount in ${currency}, such as 2500.`);
    if (typeof minor !== "number") return minor;
    body.budget_minor = minor;
  }
  if (kind === "creative_swap") {
    const adaptation = text(form, "adaptation_id");
    if (!adaptation) return { error: "Choose the approved creative the new ad shows." };
    body.adaptation_id = adaptation;
  }
  if (kind === "audience_change") {
    const audience = audienceOf(form, "aud_");
    const wrong = audienceProblem(audience);
    if (wrong) return { error: wrong };
    body.audience = audience;
  }
  return body;
}

/** The most a campaign's budget, or a budget, may hold (mos.ads.models.MAX_BUDGET_MINOR). */
export const MAX_BUDGET_MINOR = 10 ** 15;

const tooLarge = (currency: string) => ({
  error: `That is more than any budget can hold (${formatMinor(MAX_BUDGET_MINOR, currency)}). Write a smaller amount.`,
});

/**
 * A budget amount in minor units, or what is wrong with it: `notAmount` when it is not an
 * amount, and "too large" for a number past what any budget holds (toMinor gives null
 * for those too, so they are told apart here).
 */
export function budgetAmount(raw: string, currency: string, notAmount: string): number | { error: string } {
  const minor = toMinor(raw, currency);
  if (minor === null) {
    const whole = /^\+?(\d+)(?:\.\d*)?$/.exec(raw.trim().replaceAll(",", ""))?.[1];
    if (whole && BigInt(whole) * 10n ** BigInt(exponent(currency)) > BigInt(MAX_BUDGET_MINOR)) return tooLarge(currency);
    return { error: notAmount };
  }
  if (minor <= 0) return { error: notAmount };
  if (minor > MAX_BUDGET_MINOR) return tooLarge(currency);
  return minor;
}
/** What is wrong with an audience, in plain words, before the API answers in field codes. */
export function audienceProblem(a: AudienceIn): string | null {
  if (a.age_min > a.age_max) return "The youngest age must be at most the oldest.";
  return placesProblem(a.locations, placeName);
}

/** Days from the first to the last, both counted; null when either is not a day. */
function daysBetween(first: string, last: string): number | null {
  const a = Date.parse(`${first}T00:00:00Z`);
  const b = Date.parse(`${last}T00:00:00Z`);
  if (Number.isNaN(a) || Number.isNaN(b)) return null;
  return Math.round((b - a) / 86_400_000) + 1;
}

type ChangeBody = Schemas["CampaignChangeIn"];

/** The change-a-draft form: only what was filled in is sent; the version guards the change. */
export function changeBody(form: FormData, currency: string): ChangeBody | { error: string } {
  const version = Number(text(form, "version"));
  if (!Number.isInteger(version) || version < 1) return { error: "Refresh the page and try again." };
  const body: ChangeBody = { version };
  const destination = text(form, "destination_url").trim();
  if (destination) {
    if (!/^https:\/\/\S+$/.test(destination)) return { error: "The link must start with https:// and have no spaces." };
    body.destination_url = destination;
  }
  const amount = text(form, "budget").trim();
  if (amount) {
    const minor = budgetAmount(amount, currency, `Write the budget as an amount in ${currency}, such as 2000.`);
    if (typeof minor !== "number") return minor;
    body.budget_minor = minor;
  }
  const first = text(form, "first_day");
  const last = text(form, "last_day");
  if (first) body.first_day = first;
  if (last) body.last_day = last;
  if (first && last && last < first) return { error: "The last day is before the first." };
  return body;
}

/** "5/4" (the most a day may spend, as a fraction of a daily budget) → [5, 4]; [1, 1] otherwise. */
export function dayMostOf(raw: string): [number, number] {
  const m = /^(\d{1,3})\/(\d{1,3})$/.exec(raw.trim());
  if (!m) return [1, 1];
  const num = Number(m[1]);
  const den = Number(m[2]);
  return num >= den && den > 0 ? [num, den] : [1, 1];
}

type DestinationParts = Pick<DraftBody, "destination" | "chat" | "lead_form">;

const lines = (form: FormData, name: string): string[] =>
  form
    .getAll(name)
    .map((v) => (typeof v === "string" ? v.trim() : ""))
    .filter(Boolean);

/**
 * A chat ad's greeting and ready questions, or a form ad's form, from the draft form's
 * `chat_*` and `form_*` fields; what is wrong in plain words before the API answers.
 */
export function destinationOf(form: FormData, where: Destination): DestinationParts | { error: string } {
  if (where === "whatsapp") {
    const greeting = text(form, "chat_greeting").trim();
    if (!greeting) return { error: "Write the greeting your WhatsApp chat opens with." };
    return { destination: where, chat: { greeting, ice_breakers: lines(form, "chat_question").slice(0, 3) } };
  }
  if (where === "lead_form") {
    const fields = lines(form, "form_field").filter((f): f is "full_name" | "email" | "phone" | "city" => f in FORM_FIELD_WORDS);
    if (!fields.includes("phone") && !fields.includes("email")) return { error: "The form must ask for a phone number or an email address." };
    const privacy = text(form, "form_privacy_url").trim();
    if (!/^https:\/\/\S+$/.test(privacy)) return { error: "Add the link to your privacy policy: an https:// address. Every form shows one." };
    const thanks = text(form, "form_thank_you").trim();
    if (!thanks) return { error: "Write what people see after they send the form." };
    const used = new Set<string>();
    const questions = lines(form, "form_question")
      .slice(0, 3)
      .map((label, n) => {
        const base = label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 30);
        let key = /^[a-z]/.test(base) ? base : `question_${n + 1}`;
        if (key in FORM_FIELD_WORDS || used.has(key)) key = `question_${n + 1}`;
        used.add(key);
        return { key, label: label.slice(0, 80) };
      });
    const consent = text(form, "form_consent").trim();
    const channel = text(form, "form_consent_channel") === "email" ? "email" : "whatsapp";
    if (consent && channel === "whatsapp" && !fields.includes("phone")) {
      return { error: "Offers on WhatsApp go to a phone number: ask for one in the form, or send offers by email." };
    }
    if (consent && channel === "email" && !fields.includes("email")) {
      return { error: "Offers by email go to an email address: ask for one in the form, or send offers on WhatsApp." };
    }
    const picked = text(form, "form_button");
    const button = (["SIGN_UP", "GET_QUOTE", "LEARN_MORE", "APPLY_NOW", "SUBSCRIBE"] as const).find((b) => b === picked) ?? "SIGN_UP";
    return {
      destination: where,
      lead_form: {
        fields,
        questions,
        privacy_url: privacy,
        privacy_text: "Privacy policy",
        thank_you: thanks,
        ...(consent ? { consent } : {}),
        consent_channel: channel,
        button,
      },
    };
  }
  return { destination: "website" };
}

/** A draft from the draft form. */
export function draftBody(form: FormData): DraftBody | { error: string } {
  const currency = text(form, "currency").trim().toUpperCase();
  const minor = budgetAmount(text(form, "budget"), currency, `Write the budget as an amount in ${currency}, such as 2000.`);
  if (typeof minor !== "number") return minor;
  const kind = text(form, "budget_kind") === "lifetime" ? "lifetime" : "daily";
  const days = daysBetween(text(form, "first_day"), text(form, "last_day"));
  const [num, den] = dayMostOf(text(form, "day_most"));
  // A day may spend past a daily budget (Meta 25% more, Google twice): count it, rounded up.
  const most = kind === "daily" && days !== null && days > 0 ? Math.ceil((minor * days * num) / den) : minor;
  if (most > MAX_BUDGET_MINOR) {
    return { error: `That is more than any budget can hold (${formatMinor(MAX_BUDGET_MINOR, currency)}). Write a smaller amount.` };
  }
  const audience = audienceOf(form);
  const wrong = audienceProblem(audience);
  if (wrong) return { error: wrong };
  const where = (["website", "whatsapp", "lead_form"] as const).find((d) => d === text(form, "destination")) ?? "website";
  const destination = where === "website" ? text(form, "destination_url").trim() : "";
  if (destination && !/^https:\/\/\S+$/.test(destination)) {
    return { error: "The link must start with https:// and have no spaces." };
  }
  const sent = destinationOf(form, where);
  if ("error" in sent) return sent;
  const launch = decisionOf(form, "launch_");
  if ("error" in launch) return launch;
  const objective = text(form, "objective").trim();
  return {
    integration_account_id: text(form, "integration_account_id"),
    adaptation_id: text(form, "adaptation_id"),
    name: text(form, "name").trim(),
    ...(objective ? { objective } : {}),
    hypothesis: text(form, "hypothesis"),
    kpi_key: text(form, "kpi_key").trim(),
    audience,
    ...(destination ? { destination_url: destination } : {}),
    ...sent,
    budget_kind: kind,
    budget_minor: minor,
    currency,
    first_day: text(form, "first_day"),
    last_day: text(form, "last_day"),
    launch,
  };
}

/**
 * The decisions a campaign can take now, by its status: while the platform learns only a
 * pause or a resume; after it, a new budget, and new creative or a new audience where the
 * product made the campaign's ad (``ad``) or ad group (``group``).
 */
export function decisionKinds(
  status: AdCampaign["status"],
  learning: boolean,
  made: { group?: boolean; ad?: boolean } = {},
): DecisionBody["kind"][] {
  const turn = status === "active" ? "pause" : status === "paused" ? "resume" : null;
  if (turn === null) return [];
  if (learning) return [turn];
  const out: DecisionBody["kind"][] = [turn, "budget_change"];
  if (made.ad) out.push("creative_swap");
  if (made.group) out.push("audience_change");
  return out;
}

/**
 * Why a decision on the ad or its audience is not offered now, in plain words (empty when
 * both are). ``until`` is the end of the learning period, already formatted.
 */
export function notOffered(
  status: AdCampaign["status"],
  learningUntil: string | null,
  made: { group?: boolean; ad?: boolean; endsFirst?: boolean },
): string[] {
  if (status !== "active" && status !== "paused") return [];
  // Ending while it settles in, it never gets past it (stillLearningNote says so).
  if (made.endsFirst) return [];
  if (learningUntil !== null) {
    return [`The creative and who sees it can change once the platform has learned, after ${learningUntil}.`];
  }
  const out: string[] = [];
  if (!made.group) out.push("Who sees it can't be changed here: no ad group was made here for this campaign.");
  else if (!made.ad) out.push("The creative can't be changed here: no ad was made here for this campaign.");
  return out;
}

/** The platform's own words for an ad group and its audience, shown on hover. */
export function platformTerms(platform: string | undefined): { group: string; audience: string } {
  if (platform?.includes("google")) {
    return { group: "Google Ads calls this an ad group.", audience: "Google Ads calls this the ad group's targeting (its criteria)." };
  }
  if (platform?.includes("meta")) {
    return { group: "Meta calls this an ad set.", audience: "Meta calls this the ad set's targeting." };
  }
  return {
    group: "Meta calls this an ad set; Google Ads calls it an ad group.",
    audience: "The platforms call this targeting.",
  };
}

type Creative = { channel: string; format: string; copy: Record<string, string | string[]> };

/**
 * What a decision changes, in words: a new budget, the new creative against the one it
 * replaced, or the new audience against the one before. ``creatives`` names creative by id.
 */
export function changeLine(d: Pick<AdDecision, "kind" | "change">, currency: string, creatives: Map<string, Creative> = new Map()): string | null {
  const ch = d.change as {
    previous_minor?: number;
    budget_minor?: number;
    budget_kind?: string;
    adaptation_id?: string;
    previous_adaptation_id?: string;
    audience?: Audience;
    previous?: Audience;
  };
  if (d.kind === "budget_change") {
    if (typeof ch.budget_minor !== "number") return null;
    const unit = ch.budget_kind === "daily" ? " a day" : " in total";
    const from = typeof ch.previous_minor === "number" ? `${formatMinor(ch.previous_minor, currency)} to ` : "";
    return `${from}${formatMinor(ch.budget_minor, currency)}${unit}`;
  }
  if (d.kind === "creative_swap") {
    const name = (id: string | undefined) => {
      const c = id ? creatives.get(id) : undefined;
      return c ? creativeLabel(c) : "other approved creative";
    };
    const was = ch.previous_adaptation_id ? ` (was ${name(ch.previous_adaptation_id)})` : "";
    return `A new ad shows ${name(ch.adaptation_id)}${was}`;
  }
  if (d.kind === "audience_change" && ch.audience) {
    return `Now reaches ${audienceLine(ch.audience)}${ch.previous ? ` (was ${audienceLine(ch.previous)})` : ""}`;
  }
  return null;
}

const GENDER_WORDS: Record<string, string> = { female: "women", male: "men" };

const named = (kind: "region" | "language") => {
  const names = new Intl.DisplayNames(["en"], { type: kind, fallback: "code" });
  return (code: string): string => {
    try {
      return names.of(code) ?? code;
    } catch {
      return code;
    }
  };
};
/** A country's name from its two-letter code ("India" for "IN"); the code when unknown
 * (states and cities read through `placeLabel`). */
export const placeName = named("region");
const languageName = named("language");

/**
 * Whom an ad group reaches, in plain words: "In India, United Arab Emirates · ages 25 to 44
 * · women · speaking English, Hindi · interested in Travel".
 */
export function audienceLine(raw: Audience | Record<string, unknown> | null | undefined): string {
  const a = (raw ?? {}) as Audience;
  const places = (a.locations ?? []).map((c) => placeLabel(c, placeName)).join(", ");
  const parts = [places ? `In ${places}` : "No places"];
  const top = a.age_max === 65 || a.age_max === undefined ? "65+" : String(a.age_max);
  parts.push(`ages ${a.age_min ?? 18} to ${top}`);
  parts.push(a.genders?.length ? a.genders.map((g) => GENDER_WORDS[g] ?? g).join(" and ") : "everyone");
  if (a.languages?.length) parts.push(`speaking ${a.languages.map(languageName).join(", ")}`);
  if (a.interests?.length) parts.push(`interested in ${a.interests.map((i) => i.name || i.id).join(", ")}`);
  return parts.join(" · ");
}

/** An audience's interests as a hidden form value, so a change of the rest keeps them. */
export const interestsValue = (a: Audience | null | undefined): string =>
  JSON.stringify((a?.interests ?? []).map((i) => ({ id: i.id, name: i.name ?? "" })));

function interestsOf(raw: string): { id: string; name: string }[] {
  if (!raw.trim()) return [];
  try {
    const list: unknown = JSON.parse(raw);
    if (!Array.isArray(list)) return [];
    return list.flatMap((i: unknown) => {
      const o = i as { id?: unknown; name?: unknown };
      return typeof o?.id === "string" ? [{ id: o.id, name: typeof o.name === "string" ? o.name : "" }] : [];
    });
  } catch {
    return [];
  }
}

/** The audience fields of a form (``prefix`` names them), in the API's shape. */
export function audienceOf(form: FormData, prefix = ""): AudienceIn {
  const gender = text(form, `${prefix}genders`);
  const interests = interestsOf(text(form, `${prefix}interests`));
  return {
    locations: refsOf(text(form, `${prefix}locations`)),
    age_min: Number(text(form, `${prefix}age_min`) || 18),
    age_max: Number(text(form, `${prefix}age_max`) || 65),
    genders: gender === "female" || gender === "male" ? [gender] : [],
    languages: [...new Set(form.getAll(`${prefix}languages`).flatMap((v) => (typeof v === "string" ? refsOf(v) : [])))],
    ...(interests.length ? { interests } : {}),
  };
}

/**
 * Whether the platform still learns (only a pause or a resume until then). Only a running
 * campaign settles in: an ended, cancelled or failed one does not, whatever its date says.
 */
export const learning = (c: Pick<AdCampaign, "learning_until" | "status">, now: Date = new Date()): boolean =>
  (c.status === "active" || c.status === "paused") && c.learning_until !== null && new Date(c.learning_until) > now;

/** The day after a YYYY-MM-DD day. */
const nextDay = (day: string): string => {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
};

/**
 * Whether the campaign ends before (or as) it settles in: settling-in lasts to the end of
 * its last day or later, in the ad account's zone. Then nothing but a pause or a resume
 * can ever change it.
 */
export function endsWhileLearning(c: Pick<AdCampaign, "learning_until" | "last_day" | "time_zone">): boolean {
  if (c.learning_until === null) return false;
  return todayIn(c.time_zone, new Date(c.learning_until)) > c.last_day;
}

/**
 * When a decision is judged, in plain words. A decision's days that run past the
 * campaign's last day hold no numbers of its own, so the line says only its days count.
 */
export function judgedLine(evaluateAfter: string, lastDay: string): string {
  const after = evaluateAfter.slice(0, 10);
  if (after > nextDay(lastDay)) {
    return `Judged after ${formatDay(after)}. The campaign ends on ${formatDay(lastDay)}, so only the numbers up to then count.`;
  }
  return `Judged from the numbers after ${formatDay(after)}.`;
}

/** "linkedin post: Five hill stations within two hours…" for the creative picker. */
export function creativeLabel(a: { channel: string; format: string; copy: Record<string, string | string[]> }): string {
  const raw = [a.copy.headline, a.copy.text, a.copy.subject].find((v) => typeof v === "string" && v.trim());
  const words = typeof raw === "string" ? raw.trim() : "No text";
  const short = words.length > 60 ? `${words.slice(0, 59)}…` : words;
  // "LinkedIn post: …", in the Studio's names for the channel and format.
  return `${placement(a)}: ${short}`;
}

/**
 * "₹4,100.00 reported, ₹2,500.00 allowed: ₹1,600.00 over" for a day of an ad account.
 * The over amount adds up each campaign's own excess: a campaign under its allowance does
 * not make up for one past it, and a campaign can be over by what a day adds to its earlier
 * days. When the account's totals do not subtract to it, the line says what each number is.
 */
export function spendCheckLine(c: Pick<SpendCheck, "reported_minor" | "allowed_minor" | "over_minor" | "currency">): string {
  const money = (minor: number) => formatMinor(minor, c.currency);
  if (c.reported_minor - c.allowed_minor === c.over_minor) {
    return `${money(c.reported_minor)} reported, ${money(c.allowed_minor)} allowed: ${money(c.over_minor)} over`;
  }
  return `${money(c.reported_minor)} reported and ${money(c.allowed_minor)} allowed for all its campaigns. ${money(c.over_minor)} over: what the campaigns below spent past what each was allowed.`;
}

/** Our campaigns' names by the platform's id for them (`platform_ref`), to name a ref. */
export function namesByRef(campaigns: readonly Pick<AdCampaign, "platform_ref" | "name">[]): Map<string, string> {
  return new Map(campaigns.flatMap((c) => (c.platform_ref ? [[c.platform_ref, c.name] as [string, string]] : [])));
}

/**
 * A platform campaign as people read it: our campaign's name when it was made here, else
 * "campaign no. 20059666201", the trailing number of the platform's id
 * ("customers/5231822284/campaigns/20059666201" for Google).
 */
export function campaignRefName(ref: string, names: ReadonlyMap<string, string>): string {
  return names.get(ref) ?? `campaign no. ${ref.split("/").filter(Boolean).pop() ?? ref}`;
}

const capital = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);

/** The campaigns that spent past what they were allowed, and whether the product reserved for them. */
export function overCampaigns(c: Pick<SpendCheck, "campaigns" | "currency">, names: ReadonlyMap<string, string> = new Map()): string[] {
  return c.campaigns
    .filter((x) => x.over_minor > 0)
    .map(
      (x) =>
        `${capital(campaignRefName(x.campaign_ref, names))}: ${formatMinor(x.over_minor, c.currency)} over${x.reserved ? "" : " (made on the platform itself, so nothing was set aside for it here)"}`,
    );
}

/** How a platform runs paid campaigns, as the connectors list says (`ConnectorOut.ads`). */
export type AdRules = Schemas["ConnectorAdsOut"];

/**
 * The platforms' objectives (Meta) and campaign types (Google) in plain words, with a line
 * on what each asks the platform for. The platform's own term is shown beside the words.
 * An objective without an entry here is shown by its term.
 */
export const OBJECTIVE_WORDS: Record<string, { plain: string; explanation: string }> = {
  OUTCOME_TRAFFIC: { plain: "Visits to your website", explanation: "The platform shows the ad to people likely to click through to your link." },
  OUTCOME_AWARENESS: { plain: "Be seen by more people", explanation: "The platform shows the ad to as many people as it can for the budget." },
  OUTCOME_ENGAGEMENT: { plain: "Likes, comments and messages", explanation: "The platform shows the ad to people likely to react, comment or message you." },
  OUTCOME_LEADS: { plain: "Enquiries from possible customers", explanation: "The platform looks for people likely to leave their details or ask about you." },
  OUTCOME_SALES: { plain: "Sales and bookings", explanation: "The platform looks for people likely to buy or book." },
  OUTCOME_APP_PROMOTION: { plain: "Installs of your app", explanation: "The platform looks for people likely to install your app." },
  SEARCH: { plain: "Show up in Google searches", explanation: "Text ads beside Google's results when people search for what you offer." },
  DISPLAY: { plain: "Picture ads on other websites", explanation: "Image ads on websites and apps that show Google ads." },
  VIDEO: { plain: "Video ads on YouTube", explanation: "Video ads before, during or beside YouTube videos." },
  PERFORMANCE_MAX: { plain: "Everywhere Google shows ads", explanation: "Google chooses where to show the ad: Search, YouTube, Gmail, Maps and more." },
  DEMAND_GEN: { plain: "Ads in YouTube, Discover and Gmail", explanation: "Picture and video ads in people's feeds on Google's apps." },
  SHOPPING: { plain: "Your products in Google Shopping", explanation: "Product listings with a picture and price; needs a product feed." },
};

export const objectiveName = (objective: string): string => OBJECTIVE_WORDS[objective]?.plain ?? objective;

/** A platform's objectives in the order a form offers them: as listed above, unknown ones last. */
export function objectiveOrder(objectives: readonly string[]): string[] {
  const rank = (o: string) => {
    const i = Object.keys(OBJECTIVE_WORDS).indexOf(o);
    return i === -1 ? Number.MAX_SAFE_INTEGER : i;
  };
  return [...objectives].sort((a, b) => rank(a) - rank(b));
}

/**
 * The objective a new campaign starts on: the first offered whose campaigns get an ad made
 * here from the approved post (visits to the website, on Meta), else the platform's first.
 */
export function defaultObjective(rules: Pick<AdRules, "objectives" | "ad_objectives">): string {
  return objectiveOrder(rules.objectives).find((o) => rules.ad_objectives.includes(o)) ?? rules.objectives[0] ?? "";
}

/** Where an ad sends people: a website, a WhatsApp chat or a form inside the ad. */
export type Destination = "website" | "whatsapp" | "lead_form";

export const DESTINATION_WORDS: Record<Destination, { label: string; hint: string; art: "globe" | "message-circle" | "clipboard-list" }> = {
  website: { label: "Your website", hint: "The ad links to a page of yours.", art: "globe" },
  whatsapp: {
    label: "A WhatsApp chat",
    hint: "A tap opens a chat with your number. Your sales assistant answers at once.",
    art: "message-circle",
  },
  lead_form: {
    label: "A form in the ad",
    hint: "People leave their details inside Facebook or Instagram. They land in Contacts.",
    art: "clipboard-list",
  },
};

type DestinationRules = Pick<AdRules, "objectives" | "ad_objectives"> & Partial<Pick<AdRules, "chat_objectives" | "form_objectives">>;

/** The aims whose ads made here send people there (the API's ad, chat and form objectives). */
export function objectivesFor(rules: DestinationRules, destination: Destination): string[] {
  if (destination === "whatsapp") return rules.chat_objectives ?? [];
  if (destination === "lead_form") return rules.form_objectives ?? [];
  return rules.ad_objectives;
}

/** The places the platform's ads made here can send people, website first. */
export function destinationsOffered(rules: DestinationRules): Destination[] {
  return (["website", "whatsapp", "lead_form"] as const).filter((d) => d === "website" || objectivesFor(rules, d).length > 0);
}

/** The aim a chat or form ad starts on: "Engagement" for a chat and "Leads" for a form on Meta. */
const PREFERRED_AIM: Partial<Record<Destination, string>> = { whatsapp: "OUTCOME_ENGAGEMENT", lead_form: "OUTCOME_LEADS" };

export function destinationObjective(rules: DestinationRules, destination: Destination): string {
  if (destination === "website") return defaultObjective(rules);
  const offered = objectivesFor(rules, destination);
  const preferred = PREFERRED_AIM[destination];
  if (preferred && offered.includes(preferred)) return preferred;
  return objectiveOrder(offered)[0] ?? defaultObjective(rules);
}

/** The ad's button as Meta shows it, for the preview. */
export const FORM_BUTTON_WORDS: Record<string, string> = {
  SIGN_UP: "Sign up",
  GET_QUOTE: "Get quote",
  LEARN_MORE: "Learn more",
  APPLY_NOW: "Apply now",
  SUBSCRIBE: "Subscribe",
};

/** What a form asks for, filled in from the person's profile. */
export const FORM_FIELD_WORDS: Record<string, string> = {
  full_name: "Full name",
  phone: "Phone number",
  email: "Email address",
  city: "City",
};

/** Where a campaign's ads take people, in a line: "A WhatsApp chat, opening with “Hi!”". */
export function destinationLine(c: Pick<AdCampaign, "destination" | "destination_detail">): string {
  const detail = c.destination_detail ?? {};
  if (c.destination === "whatsapp") {
    const greeting = typeof detail.greeting === "string" ? detail.greeting : "";
    return greeting ? `A WhatsApp chat, opening with “${greeting}”` : "A WhatsApp chat";
  }
  if (c.destination === "lead_form") {
    const form = (detail.form ?? {}) as { fields?: string[]; questions?: { label?: string }[] };
    const asks = [...(form.fields ?? []).map((f) => FORM_FIELD_WORDS[f] ?? f), ...(form.questions ?? []).map((q) => q.label ?? "")]
      .filter(Boolean)
      .join(", ");
    return asks ? `A form in the ad asking for: ${asks}` : "A form in the ad";
  }
  return "Your website";
}

/** What this app makes on the platform for a campaign with this objective, in words. */
export function madeHere(
  rules: DestinationRules & Pick<AdRules, "ad_group_objectives">,
  objective: string,
  destination: Destination = "website",
): string {
  if (destination !== "website") {
    const words = destination === "whatsapp" ? "chat" : "form";
    return objectivesFor(rules, destination).includes(objective)
      ? `This app makes the campaign and its ${words} ad from your approved post.`
      : `${words === "chat" ? "Chat" : "Form"} ads are not made for this aim: pick another.`;
  }
  if (rules.ad_objectives.includes(objective)) return "This app makes the campaign and its ad from your approved post.";
  if (rules.ad_group_objectives.includes(objective)) {
    return "This app makes the campaign and who it reaches; you write its ads on the platform.";
  }
  return "This app makes the campaign only; you add its ads on the platform.";
}

/** The number that judges a campaign best fits what it aims for (when the platform gives it). */
const SUGGESTED_KPI: Record<string, string> = {
  OUTCOME_TRAFFIC: "cpc",
  OUTCOME_AWARENESS: "cpm",
  OUTCOME_ENGAGEMENT: "ctr",
  OUTCOME_LEADS: "cpl",
  SEARCH: "cpc",
  DISPLAY: "cpm",
  VIDEO: "cpm",
};

export function suggestedKpi(objective: string, kpis: readonly string[]): string {
  const wanted = SUGGESTED_KPI[objective];
  if (wanted && kpis.includes(wanted)) return wanted;
  return kpis.includes("cpc") ? "cpc" : (kpis[0] ?? "cpc");
}

/** "www.example.com" for an https:// link, null for anything else. */
export function linkHost(link: string): string | null {
  try {
    const url = new URL(link.trim());
    return url.protocol === "https:" && url.hostname.includes(".") ? url.hostname : null;
  } catch {
    return null;
  }
}

/**
 * What keeps the ad from being made from this post, in words, as the launch check
 * (`ad_ready`) will judge it; empty when nothing does. Whether each image is a stored JPEG
 * or PNG is checked at launch, not here.
 */
export function adGaps(creative: { text: string; images: readonly string[] } | undefined, link: string): string[] {
  const out: string[] = [];
  if (!creative) return ["Choose the post the ad is made from."];
  if (!creative.text.trim()) out.push("The post has no text for the ad: add it in the Studio.");
  if (creative.images.length === 0) out.push("The post has no picture: an ad here shows one.");
  if (!linkHost(link)) out.push("Add where the ad links to: an https:// address.");
  return out;
}

/**
 * A 422 `audience_not_offered` names what of the audience the platform does not take
 * (`detail.refused`, such as "Google Ads ad groups take no languages here"): said as one
 * sentence, or null when the detail has no such list.
 */
export function audienceRefused(detail: unknown): string | null {
  const refused = typeof detail === "object" && detail !== null ? (detail as { refused?: unknown }).refused : undefined;
  const parts = Array.isArray(refused) ? refused.filter((x): x is string => typeof x === "string" && x.trim() !== "") : [];
  if (!parts.length) return null;
  return `The platform does not take that audience: ${parts.join("; ")}.`;
}

/**
 * The ad account's currency from a 422 `currency_mismatch`: `detail.currency`, or the
 * title's "the ad account spends in USD, not INR"; null when neither says it.
 */
export function accountCurrency(detail: unknown, title?: string | null): string | null {
  const given = typeof detail === "object" && detail !== null ? (detail as { currency?: unknown }).currency : undefined;
  if (typeof given === "string" && /^[A-Z]{3}$/.test(given)) return given;
  const said = `${typeof detail === "string" ? detail : ""} ${title ?? ""}`;
  return /spends in ([A-Z]{3})/.exec(said)?.[1] ?? null;
}

type OnAccount = Pick<AdCampaign, "status" | "integration_account_id">;

const campaignsWord = (n: number, kind: string) => `${n} ${kind} campaign${n === 1 ? "" : "s"}`;

/**
 * What an ad account's card says about the campaigns on it: while one is launching or
 * active it cannot be disconnected (the API refuses, `campaigns_running`); paused ones stay
 * paused on the platform and can't be resumed or read here once it is gone. Null when no
 * campaign is concerned.
 */
export function accountCampaignsNote(
  account: Pick<Account, "id" | "status">,
  campaigns: readonly OnAccount[],
): { tone: "info" | "warning" | "danger"; text: string } | null {
  const on = campaigns.filter((c) => c.integration_account_id === account.id);
  const live = on.filter((c) => c.status === "active" || c.status === "launching").length;
  const paused = on.filter((c) => c.status === "paused").length;
  if (account.status !== "connected") {
    if (live + paused === 0) return null;
    return {
      tone: "danger",
      text: `This account is not connected, so this app can't pause, resume or read the spend of the ${campaignsWord(live + paused, live ? "running or paused" : "paused")} on it. Reconnect it to control ${live + paused === 1 ? "it" : "them"} again.`,
    };
  }
  if (live > 0) {
    return {
      tone: "warning",
      text:
        live === 1
          ? `${campaignsWord(live, "running")} on this account: pause it before you disconnect it. Once disconnected, it would keep running on the platform, and this app could no longer pause it, read what it spends or hold it to your budgets.`
          : `${campaignsWord(live, "running")} on this account: pause them before you disconnect it. Once disconnected, they would keep running on the platform, and this app could no longer pause them, read what they spend or hold them to your budgets.`,
    };
  }
  if (paused > 0) {
    return {
      tone: "info",
      text: `${campaignsWord(paused, "paused")} on this account. If you disconnect it, ${paused === 1 ? "it stays paused on the platform, but this app can't resume it or read its spend" : "they stay paused on the platform, but this app can't resume them or read their spend"} until you reconnect.`,
    };
  }
  return null;
}

/** What a campaign page says when its ad account is no longer connected; null while it is. */
export function accountGoneNote(account: Pick<Account, "status" | "display_name"> | undefined, c: Pick<AdCampaign, "status">): string | null {
  if (!account || account.status === "connected") return null;
  if (c.status === "draft" || c.status === "cancelled" || c.status === "ended") return null;
  const why = account.status === "expired" ? "its sign-in expired" : "it was disconnected";
  return `The ad account ${account.display_name} is not connected (${why}). This app can no longer pause or resume this campaign, read what it spends or hold it to your budgets. If it is still on the platform, it keeps doing what it did. Reconnect the account under Connected accounts to control it again.`;
}

/**
 * The spend line of a campaign page: what the platform reported, of the most it can cost.
 * After launch and before the platform's first read, spend is not known yet (missing, not
 * ₹0.00); before launch nothing is spent.
 */
export function spendTotalLine(spend: AdSpend, launched: boolean): string {
  const money = (minor: number) => formatMinor(minor, spend.currency);
  const most = spend.most_minor !== null ? ` of at most ${money(spend.most_minor)}` : "";
  if (launched && spend.last_read_at === null) {
    const cap = spend.most_minor !== null ? ` It can cost at most ${money(spend.most_minor)}.` : "";
    return `Spend not read from the platform yet.${cap}`;
  }
  return `${money(spend.spent_minor)} spent (${money(spend.confirmed_minor)} final, ${money(spend.estimated_minor)} still an estimate)${most}.`;
}

export type AutomaticPause = Schemas["AutomaticPauseOut"];

/** A campaign's history: the decisions people made and the pauses no person decided, oldest first. */
export type HistoryEntry = { kind: "decision"; at: string; d: AdDecision } | { kind: "automatic"; at: string; p: AutomaticPause };

export function historyOf(decisions: readonly AdDecision[], automatic: readonly AutomaticPause[]): HistoryEntry[] {
  const out: HistoryEntry[] = [
    ...decisions.map((d): HistoryEntry => ({ kind: "decision", at: d.created_at, d })),
    ...automatic.map((p): HistoryEntry => ({ kind: "automatic", at: p.requested_at, p })),
  ];
  // Stable: entries at the same moment keep their order (decisions first).
  return out
    .map((e, i) => ({ e, i, t: Date.parse(e.at) }))
    .sort((a, b) => a.t - b.t || a.i - b.i)
    .map((x) => x.e);
}

/** What the Decide card says while the platform settles in. */
export function stillLearningNote(status: AdCampaign["status"], endsFirst = false): string {
  if (endsFirst) {
    return "It ends before it settles in on the platform, so it can only be paused or resumed: its budget, creative and who sees it stay as they are.";
  }
  return `While it settles in on the platform, only a ${status === "active" ? "pause" : "resume"} changes the campaign. A new budget, creative or audience can be decided once it has settled in.`;
}

/**
 * The ad accounts a brand's campaigns run on, in the order first used, each with its
 * label ("Simulated Meta Ads: Meta two"), for the Ads list's account filter.
 */
export function campaignAccounts(
  campaigns: readonly Pick<AdCampaign, "integration_account_id">[],
  accounts: readonly Pick<Account, "id" | "platform" | "display_name">[],
  label: (platform: string) => string = (p) => p,
): { id: string; label: string }[] {
  const seen = new Set<string>();
  const out: { id: string; label: string }[] = [];
  for (const c of campaigns) {
    if (seen.has(c.integration_account_id)) continue;
    seen.add(c.integration_account_id);
    const a = accounts.find((x) => x.id === c.integration_account_id);
    out.push({ id: c.integration_account_id, label: a ? `${label(a.platform)}: ${a.display_name}` : "An ad account" });
  }
  return out;
}

export type AdLeads = Schemas["AdLeadsOut"];
export type AdLead = Schemas["AdLeadOut"];

/** The last ``days`` days up to ``today`` (YYYY-MM-DD, the campaign's zone), oldest first,
 * each with its forms and chats; a day with none counts 0 here because every lead the
 * campaign brought is a row we keep (these are our own records, not a platform number). */
export function leadDays(leads: AdLeads, today: string, days = 14): { day: string; forms: number; chats: number }[] {
  const by = new Map<string, { forms: number; chats: number }>();
  for (const d of leads.days) {
    const row = by.get(d.day) ?? { forms: 0, chats: 0 };
    if (d.kind === "form") row.forms += d.count;
    else row.chats += d.count;
    by.set(d.day, row);
  }
  const end = new Date(`${today}T00:00:00Z`);
  return Array.from({ length: days }, (_, n) => {
    const at = new Date(end);
    at.setUTCDate(end.getUTCDate() - (days - 1 - n));
    const day = at.toISOString().slice(0, 10);
    return { day, ...(by.get(day) ?? { forms: 0, chats: 0 }) };
  });
}

/** What a lead's row says under the name: how they came, and what they gave. */
export function leadNote(lead: AdLead): string {
  const how = lead.kind === "form" ? "Sent the form" : "Started a WhatsApp chat";
  const reach = [lead.has_phone ? "phone" : null, lead.has_email ? "email" : null].filter(Boolean);
  const gave = reach.length ? ` · gave ${reach.join(" and ")}` : "";
  const yes = lead.consented === true ? " · said yes to offers" : "";
  return `${how}${gave}${yes}`;
}

/** A name's initials for the round mark ("AR"), or a mark for a chat with no name. */
export function initials(name: string | null | undefined): string {
  const parts = (name ?? "").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  return parts
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join("");
}

/** The form's own questions by their key ("When do you want to travel?"), and "City:". */
export function answerLabels(c: Pick<AdCampaign, "destination_detail">): Record<string, string> {
  const form = (c.destination_detail?.form ?? {}) as { questions?: { key?: string; label?: string }[] };
  const out: Record<string, string> = { city: "City:" };
  for (const q of form.questions ?? []) {
    if (q.key && q.label) out[q.key] = /[?:]$/.test(q.label) ? q.label : `${q.label}:`;
  }
  return out;
}
