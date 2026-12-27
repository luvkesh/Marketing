/**
 * Budgets (backlog 7.1.1, 7.1.2, 7.1.3): spending limits the Action Gateway holds every
 * spend against, and what ad platforms report was spent. Only owners make, raise, soften,
 * unprotect or retire a budget, after a second factor; owners and admins can lower or
 * tighten one. The API checks both again.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { type FormState, optional, problemState, text } from "./form";
import { exponent, formatMinor, toMinor } from "./money";

export type Budget = components["schemas"]["BudgetOut"];
export type BudgetWindow = components["schemas"]["WindowOut"];
export type Pace = components["schemas"]["PaceOut"];
export type Reservation = components["schemas"]["ReservationOut"];
export type CampaignSpend = components["schemas"]["CampaignSpendOut"];
export type Revision = components["schemas"]["RevisionOut"];
export type BudgetBody = components["schemas"]["BudgetIn"];
export type BudgetChangeBody = components["schemas"]["BudgetChangeIn"];
export type BudgetStop = components["schemas"]["BudgetStopOut"];
export type Period = BudgetBody["period"];

/**
 * How fast the budget is going, in words: the day it runs out at this rate, or what is left
 * on its last day. A forecast from the days so far, said as one; nothing when there is
 * nothing to forecast from. Money set aside is not a daily rate (a campaign launched today
 * holds the most it can spend up to its last day; a hold for one day's spend is not spent
 * every day): only reported spending is, so when nothing else is used the line says so
 * instead of naming a rate.
 */
export function paceLine(pace: Pace | null | undefined, w: Pick<BudgetWindow, "end" | "limit_minor">, currency: string): string | null {
  if (!pace) return null;
  if (pace.status === "spent") return "The limit is reached.";
  if (pace.status === "runs_out_early" && pace.runs_out_on && pace.daily_rate_minor !== null) {
    return `At this rate (about ${formatMinor(pace.daily_rate_minor, currency)} a day) the budget is spent by ${formatDay(pace.runs_out_on)}, before its last day, ${formatDay(dayBefore(w.end))}.`;
  }
  if (pace.status === "on_track" && pace.projected_used_minor !== null && pace.daily_rate_minor !== null) {
    const left = w.limit_minor - pace.projected_used_minor;
    return `At this rate (about ${formatMinor(pace.daily_rate_minor, currency)} a day) about ${formatMinor(Math.max(left, 0), currency)} is left on ${formatDay(dayBefore(w.end))}.`;
  }
  if (pace.status === "on_track" && pace.projected_used_minor !== null) {
    const left = w.limit_minor - pace.projected_used_minor;
    return `What is used here is money set aside, not spending reported yet, so it is not a daily rate. ${formatMinor(Math.max(left, 0), currency)} is left for anything new.`;
  }
  return null;
}

/** Whether the pace line is read from a daily rate, so it is said to be a forecast. */
export function paceIsForecast(pace: Pace | null | undefined): boolean {
  return pace?.daily_rate_minor != null && (pace.status === "runs_out_early" || pace.status === "on_track");
}

/**
 * The real share used ("58% used", rounded down as the API rounds it) once half of the
 * limit is used; the tone warns from four fifths. The alerts still go out at 50, 80 and 100%.
 */
export function paceBadge(pace: Pace | null | undefined): { label: string; tone: Tone } | null {
  if (!pace?.threshold) return null;
  if (pace.used_percent > 100) return { label: `Over the limit (${pace.used_percent}% used)`, tone: "danger" };
  if (pace.threshold >= 100) return { label: "Limit reached", tone: "danger" };
  return { label: `${pace.used_percent}% used`, tone: pace.threshold >= 80 ? "warning" : "info" };
}

export const PERIODS: { value: Period; label: string }[] = [
  { value: "month", label: "Each month" },
  { value: "week", label: "Each week (from Monday)" },
  { value: "day", label: "Each day" },
  { value: "quarter", label: "Each quarter" },
  { value: "year", label: "Each year" },
  { value: "total", label: "In total, from the first day to the last" },
];

const PERIOD_LABEL = Object.fromEntries(PERIODS.map((p) => [p.value, p.label])) as Record<Period, string>;

export const RESERVATION_STATUS: Record<Reservation["status"], { label: string; tone: Tone }> = {
  held: { label: "Held", tone: "info" },
  committed: { label: "Used", tone: "success" },
  released: { label: "Given back", tone: "neutral" },
  expired: { label: "Expired", tone: "neutral" },
};

/**
 * A reservation a later budget change of its campaign replaces (r3-03): from that day it
 * counts nothing, so the row shows what it still counts, as the ledger weighs it. Until
 * the platform says the change ran, the old reservation may still count in full.
 */
export function replacedShown(
  r: Pick<Reservation, "status" | "replaced_from" | "replaced_applied" | "counted_minor">,
): { label: string; tone: Tone; counted: number | null; line: string } | null {
  if (!r.replaced_from || (r.status !== "committed" && r.status !== "held")) return null;
  const day = formatDay(r.replaced_from);
  if (!r.replaced_applied) {
    return {
      ...RESERVATION_STATUS[r.status],
      counted: null,
      line: `, a budget change replaces it from ${day} once that change runs; until then it still counts`,
    };
  }
  return {
    label: "Replaced",
    tone: "neutral",
    counted: r.counted_minor ?? 0,
    line: `, replaced by the budget change from ${day}: it counts only its days before then`,
  };
}

export const RELEASE_REASON: Record<string, string> = {
  failed: "the action failed",
  rejected: "the approval was rejected",
  withdrawn: "the person who asked withdrew it",
  expired: "the approval expired",
};

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const CURRENCY = /^[A-Z]{3}$/;
/** The most a budget may hold, in minor units (mos.budget.models.MAX_LIMIT_MINOR). */
export const MAX_LIMIT_MINOR = 10 ** 15;
// ISO 4217 codes the runtime knows, so a typo such as "XYZ" is refused before the API sees it.
const KNOWN_CURRENCIES: ReadonlySet<string> = new Set(
  typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("currency") : [],
);

/** Whether a code is a real currency; any three letters pass where the runtime has no list. */
export function knownCurrency(code: string): boolean {
  return CURRENCY.test(code) && (KNOWN_CURRENCIES.size === 0 || KNOWN_CURRENCIES.has(code));
}

/** The limit checked against the currency's decimals and the most a budget may hold. */
function limitError(raw: string, limit: number | null, currency: string): string | null {
  const digits = exponent(currency);
  const decimals = /\.(\d*)$/.exec(raw.trim())?.[1]?.replace(/0+$/, "") ?? "";
  if (limit === null && decimals.length > digits) {
    // "5000.5" yen: say why, not only how.
    return digits === 0
      ? `${currency} has no decimals: enter a whole number, for example 50000.`
      : `${currency} has at most ${digits} decimals, for example ${(50000).toFixed(digits)}.`;
  }
  if (limit === null || limit <= 0) {
    return `Enter the limit in ${currency}, for example ${digits ? (50000).toFixed(digits) : "50000"}.`;
  }
  if (limit > MAX_LIMIT_MINOR) return `The most a budget can be is ${formatMinor(MAX_LIMIT_MINOR, currency)}.`;
  return null;
}
export const CHANNEL_PATTERN = "[a-z0-9_]+";

/**
 * The channels a budget can be kept to: Meta Ads and Google Ads, any other ad channel the
 * brand has connected, and WhatsApp messages once a WhatsApp number is connected (t4-16: its
 * broadcasts ask the gateway on channel `whatsapp`), as `{ value: channel, label }` for a select.
 */
export function channelOptions(connected: readonly string[]): { value: string; label: string }[] {
  const channels = [
    ...new Set([
      ...Object.keys(AD_CHANNELS),
      ...connected.filter((c) => c.endsWith("_ads")),
      ...connected.filter((c) => c === WHATSAPP),
    ]),
  ];
  return channels.map((c) => ({ value: c, label: adChannelLabel(c) }));
}

/** The channel WhatsApp broadcasts are asked on: a budget kept to it has no ad campaigns. */
export const WHATSAPP = "whatsapp";

// Old names some runtimes still list (ICU keeps "Asia/Calcutta"), shown by today's names.
const RENAMED_ZONES: Record<string, string> = {
  "Asia/Calcutta": "Asia/Kolkata",
  "Asia/Katmandu": "Asia/Kathmandu",
  "Asia/Rangoon": "Asia/Yangon",
  "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Europe/Kiev": "Europe/Kyiv",
};

// IANA zones the runtime lists, by today's names; empty where it has no list.
const TIME_ZONES: readonly string[] =
  typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone").map((z) => RENAMED_ZONES[z] ?? z) : [];

/** Whether a zone is one the runtime knows ("Asia/Kolkata", "UTC"); the API checks it again. */
export function knownTimeZone(zone: string): boolean {
  if (!/^[A-Za-z][A-Za-z0-9_+\-/]*$/.test(zone)) return false;
  try {
    new Intl.DateTimeFormat("en", { timeZone: zone });
    return true;
  } catch {
    return false;
  }
}

/** The zones a budget's days can start in, "Kolkata (Asia/Kolkata)", with `current` always among them. */
export function timeZoneOptions(current: string): { value: string; label: string }[] {
  const zones = [...new Set([current, "UTC", ...TIME_ZONES])].filter(Boolean).sort((a, b) => a.localeCompare(b));
  return zones.map((z) => ({ value: z, label: z === "UTC" ? "UTC" : `${z.split("/").at(-1)?.replaceAll("_", " ") ?? z} (${z})` }));
}

/** "2027-01-05" → "5 Jan 2027", read as a calendar day (no time zone shift). */
export function formatDay(iso: string): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-IN", {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

/** The day before `iso`: windows end on the day after their last. */
export function dayBefore(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - 1);
  return d.toISOString().slice(0, 10);
}

/** "1 Jan 2027 to 31 Jan 2027", or one day. */
export function windowLabel(w: Pick<BudgetWindow, "start" | "end">): string {
  const last = dayBefore(w.end);
  return last === w.start ? formatDay(w.start) : `${formatDay(w.start)} to ${formatDay(last)}`;
}

/** "Each month from 1 Jan 2027", "In total from 1 Jan 2027 to 31 Mar 2027". */
export function periodLabel(b: Pick<Budget, "period" | "starts_on" | "ends_on">): string {
  const from = `from ${formatDay(b.starts_on)}`;
  const to = b.ends_on ? ` to ${formatDay(b.ends_on)}` : "";
  if (b.period === "total") return `In total ${from}${to}`;
  return `${PERIOD_LABEL[b.period as Period] ?? b.period} ${from}${to}`;
}

type Names = (id: string) => string | undefined;

/** "Whole organization", "Brand Main, meta_ads channel, campaign Diwali sale". */
export function scopeLabel(
  b: Pick<Budget, "brand_id" | "channel" | "campaign_id">,
  brandName: Names,
  campaignName: Names = () => undefined,
): string {
  const parts = [b.brand_id ? `Brand ${brandName(b.brand_id) ?? "another brand"}` : "Whole organization"];
  if (b.channel) parts.push(`${adChannelLabel(b.channel)} channel`);
  if (b.campaign_id) parts.push(`campaign ${campaignName(b.campaign_id) ?? "another campaign"}`);
  return parts.join(", ");
}

/** "₹1,200.00 used of ₹5,000.00". */
export function usedLine(w: BudgetWindow, currency: string): string {
  return `${formatMinor(w.used_minor, currency)} used of ${formatMinor(w.limit_minor, currency)}`;
}

/** "₹3,800.00 left", or how far past the limit it is. */
export function leftLine(w: BudgetWindow, currency: string): string {
  return w.remaining_minor >= 0
    ? `${formatMinor(w.remaining_minor, currency)} left`
    : `${formatMinor(-w.remaining_minor, currency)} over the limit`;
}

/**
 * "₹3,500.00 spent, ₹1,000.00 of it confirmed", as the ad platforms report it. A WhatsApp
 * budget has no ad spend: its broadcasts' charges are in what is used, settling to what Meta
 * charged as the delivery reports come in.
 */
export function spentLine(
  w: Pick<BudgetWindow, "estimated_minor" | "confirmed_minor">,
  currency: string,
  channel?: string | null,
): string {
  const spent = w.estimated_minor + w.confirmed_minor;
  if (spent === 0 && channel === "whatsapp") {
    return "WhatsApp message charges are in what is used, settling to what Meta charged";
  }
  if (spent === 0) return "No spend reported";
  if (w.estimated_minor === 0) return `${formatMinor(spent, currency)} spent, all confirmed`;
  if (w.confirmed_minor === 0) return `${formatMinor(spent, currency)} spent, not yet confirmed`;
  return `${formatMinor(spent, currency)} spent, ${formatMinor(w.confirmed_minor, currency)} of it confirmed`;
}

/**
 * A period's Spent cell in "By period": "None reported" when the platforms reported no
 * spend for its days, so a period nobody read is not shown as ₹0.00 spent (missing is not
 * zero). The platforms leave out days and campaigns with no spend, so nothing reported is
 * all the page can say.
 */
export function spentCell(
  w: Pick<BudgetWindow, "estimated_minor" | "confirmed_minor">,
  currency: string,
  channel?: string | null,
): string {
  const spent = w.estimated_minor + w.confirmed_minor;
  if (spent > 0) return formatMinor(spent, currency);
  // WhatsApp charges are not ad spend: they are in Used (spentLine).
  return channel === "whatsapp" ? "In Used" : "None reported";
}

const AD_CHANNELS: Record<string, string> = { meta_ads: "Meta Ads", google_ads: "Google Ads" };

/** "meta_ads" → "Meta Ads"; other channels as they are named. */
export function adChannelLabel(channel: string | null | undefined): string {
  if (channel === WHATSAPP) return "WhatsApp messages";
  if (!channel) return "An ad account";
  return AD_CHANNELS[channel] ?? channel;
}

/**
 * What simulated ad accounts (`data_realm` demo) count in a window: their campaigns' spend
 * and holds weigh on the budget like any other, so the page says how much of the total is
 * demo data. Lines of accounts not in `accounts` (another brand's) are not known to be demo.
 */
export function demoCountedMinor(
  spend: readonly Pick<CampaignSpend, "integration_account_id" | "counted_minor">[],
  accounts: readonly { id: string; data_realm: string }[],
): number {
  const demo = new Set(accounts.filter((a) => a.data_realm === "demo").map((a) => a.id));
  return spend.reduce((sum, c) => (c.integration_account_id && demo.has(c.integration_account_id) ? sum + c.counted_minor : sum), 0);
}

/**
 * The other brands whose campaigns count in an org-wide budget's lines, so the page reads
 * their ad accounts too (names, and which are simulated). Lines of a brand you cannot see
 * carry no brand.
 */
export function otherBrands(spend: readonly Pick<CampaignSpend, "brand_id">[], brand: string): string[] {
  return [...new Set(spend.flatMap((c) => (c.brand_id && c.brand_id !== brand ? [c.brand_id] : [])))];
}

/** "₹1,11,640.83 of what is used comes from simulated ad accounts", beside the Demo data badge. */
export function demoLine(demoMinor: number, currency: string): string {
  return `${formatMinor(demoMinor, currency)} of what is used comes from simulated ad accounts, and counts against this limit like real spend`;
}

/** Why a campaign counts what it does against the budget. */
export function countedLine(c: CampaignSpend, currency: string): string {
  if (c.waiting_launch) {
    return `${formatMinor(c.reserved_minor, currency)} set aside for its launch, waiting for an approval or for the platform`;
  }
  const spent = c.estimated_minor + c.confirmed_minor;
  if (c.reserved_minor === 0) return `Nothing set aside for it: all ${formatMinor(spent, currency)} it spent counts`;
  if (spent > c.reserved_minor) {
    return `Spent ${formatMinor(spent, currency)}, more than the ${formatMinor(c.reserved_minor, currency)} set aside: what it spent counts`;
  }
  return `${formatMinor(c.reserved_minor, currency)} set aside counts until it spends more`;
}

/**
 * How full the window is, 0 to 100, for a meter: rounded down, as the API rounds the
 * "% used" badge and the 50, 80 and 100% alerts, so the meter never shows a share the badge
 * and the alerts have not reached.
 */
export function usedPercent(w: BudgetWindow): number {
  if (w.limit_minor <= 0) return 100;
  return Math.min(100, Math.floor((w.used_minor * 100) / w.limit_minor));
}

export type Parsed<T> = { body: T; error?: undefined } | { body?: undefined; error: string };

/** The new-budget form, checked as the API will check it. */
export function readBudgetForm(form: FormData, brandId: string): Parsed<BudgetBody> {
  const name = text(form, "name");
  if (!name || name.length > 120) return { error: "Give the budget a name of up to 120 characters." };
  const period = text(form, "period") as Period;
  if (!PERIODS.some((p) => p.value === period)) return { error: "Choose how often the limit applies." };
  const startsOn = text(form, "starts_on");
  if (!DAY.test(startsOn)) return { error: "Choose the first day." };
  const endsOn = optional(form, "ends_on");
  if (endsOn !== null && !DAY.test(endsOn)) return { error: "Choose the last day, or leave it empty." };
  if (period === "total" && endsOn === null) return { error: "A budget in total needs its last day." };
  if (endsOn !== null && endsOn < startsOn) return { error: "The last day is before the first." };
  const currency = text(form, "currency").toUpperCase();
  if (!CURRENCY.test(currency)) return { error: "Enter a three-letter currency code, for example INR." };
  if (!knownCurrency(currency)) return { error: `${currency} is not a currency code. Use one such as INR or USD.` };
  const limit = toMinor(text(form, "limit"), currency);
  const badLimit = limitError(text(form, "limit"), limit, currency);
  if (badLimit || limit === null) return { error: badLimit ?? "" };
  const channel = optional(form, "channel");
  if (channel !== null && !new RegExp(`^${CHANNEL_PATTERN}$`).test(channel)) {
    return { error: "Choose the ad platform from the list, or all of them." };
  }
  const timeZone = text(form, "time_zone") || "Asia/Kolkata";
  if (!knownTimeZone(timeZone)) return { error: "Choose the time zone from the list." };
  const forBrand = text(form, "where") === "brand";
  const campaignId = optional(form, "campaign_id");
  if (campaignId !== null && !forBrand) return { error: "A campaign's budget belongs to this brand." };
  return {
    body: {
      name,
      brand_id: forBrand ? brandId : null,
      channel,
      campaign_id: campaignId,
      period,
      starts_on: startsOn,
      ends_on: endsOn,
      time_zone: timeZone,
      limit_minor: limit,
      currency,
      hard: text(form, "hard") !== "soft",
      protected: form.get("protected") === "on",
      note: optional(form, "note"),
    },
  };
}

/** The change form: every field, sent as it stands (an unchanged budget stays as it is). */
export function readChangeForm(form: FormData, budget: Pick<Budget, "currency">): Parsed<BudgetChangeBody> {
  const version = Number(text(form, "version"));
  if (!Number.isInteger(version) || version < 1) return { error: "Refresh the page and try again." };
  const name = text(form, "name");
  if (!name || name.length > 120) return { error: "Give the budget a name of up to 120 characters." };
  const limit = toMinor(text(form, "limit"), budget.currency);
  const badLimit = limitError(text(form, "limit"), limit, budget.currency);
  if (badLimit || limit === null) return { error: badLimit ?? "" };
  return {
    body: {
      version,
      name,
      limit_minor: limit,
      hard: text(form, "hard") !== "soft",
      protected: form.get("protected") === "on",
      note: optional(form, "note"),
    },
  };
}

/** Whether a change loosens the budget (mirrors mos.budget.service.loosens): then only an
 * owner may make it, after a second factor. */
export function loosens(before: Pick<Budget, "limit_minor" | "hard" | "protected">, after: BudgetChangeBody): boolean {
  return (
    (after.limit_minor ?? before.limit_minor) > before.limit_minor ||
    (before.hard && after.hard === false) ||
    (before.protected && after.protected === false)
  );
}

export const BUDGET_DONE: Record<string, string> = {
  created: "Budget made. Spends in its currency and scope are held against it from now on.",
  retired: "Budget retired. It no longer limits anything; what it held stays on record.",
};

export function budgetMessage(done: string | string[] | undefined): string | undefined {
  return typeof done === "string" ? BUDGET_DONE[done] : undefined;
}

/** "₹52,310.00 reported of ₹50,000.00 (estimated)": what reached a hard budget (7.5.2). */
export function reachedLine(s: Pick<BudgetStop, "spent_minor" | "limit_minor" | "currency" | "kind">): string {
  const kind = s.kind === "estimated" ? " (estimated: the platform may still revise it)" : "";
  return `${formatMinor(s.spent_minor, s.currency)} reported of ${formatMinor(s.limit_minor, s.currency)}${kind}`;
}

/** What a reached budget did to its campaigns. */
export function stoppedLine(s: Pick<BudgetStop, "paused" | "failed" | "settled_at">): string {
  if (s.paused === 0 && s.failed === 0) {
    return s.settled_at ? "No campaign under it was running." : "Its campaigns are being paused.";
  }
  const paused = `${s.paused} ${s.paused === 1 ? "campaign" : "campaigns"} paused`;
  if (s.failed === 0) return `${paused}.`;
  return `${paused}; ${s.failed} could not be paused: pause ${s.failed === 1 ? "it" : "them"} in the ad account.`;
}

/** A refused new budget in plain words: the API names an unknown zone in its own terms ("unknown time zone 'Mars/Base'"). */
export function budgetProblem(error: unknown): FormState {
  const state = problemState(error);
  const title = typeof error === "object" && error !== null && "title" in error ? String((error as { title: unknown }).title) : "";
  if (/time zone/i.test(title)) return { ...state, error: "Choose the time zone from the list." };
  return state;
}
