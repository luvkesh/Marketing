/**
 * Model cost report helpers (API `GET /orgs/{org}/costs`, backlog 2.7.1). Costs arrive as
 * integer nanos (billionths of the currency, ADR-018) and are formatted from exact decimal
 * strings, so no amount passes through a float.
 */

import { formatDay } from "./budgets";
import { moneyLocale } from "./money";
import { departmentName } from "./names";
import { agentName } from "./workforce";

export const GROUPS = ["department", "agent", "workflow", "task_type", "model", "brand", "requester", "day"] as const;
export type GroupBy = (typeof GROUPS)[number];

export const GROUP_LABEL: Record<GroupBy, string> = {
  department: "Department",
  agent: "AI team member",
  workflow: "Multi-step work",
  task_type: "Kind of task",
  model: "AI model",
  brand: "Brand",
  requester: "Requested by",
  day: "Day (UTC)",
};

/** The table's heading for each grouping. Written out, so "AI" and "UTC" keep their capitals. */
const GROUP_CAPTION: Record<GroupBy, string> = {
  department: "Costs by department",
  agent: "Costs by AI team member",
  workflow: "Costs by multi-step work",
  task_type: "Costs by kind of task",
  model: "Costs by AI model",
  brand: "Costs by brand",
  requester: "Costs by who asked",
  day: "Costs by day (UTC)",
};

export const groupCaption = (group: GroupBy): string => GROUP_CAPTION[group];

/** What a line without a key means for each grouping (the ledger row has no such attribution). */
export const UNATTRIBUTED: Record<GroupBy, string> = {
  department: "No department (not run by the AI team)",
  agent: "No AI team member",
  workflow: "Not part of multi-step work",
  task_type: "Unknown kind of task",
  model: "Unknown AI model",
  brand: "Organization-wide",
  requester: "Unknown",
  day: "Unknown day",
};

/** Short forms that keep their capitals in a kind of task ("SEO audit"). */
const ACRONYMS: Record<string, string> = { seo: "SEO", qa: "QA", ai: "AI", crm: "CRM", kpi: "KPI" };

const REQUESTER: Record<string, string> = { user: "A person", agent: "The AI team", system: "The app" };

export function keyLabel(groupBy: GroupBy, key: string | null, brandName: (id: string) => string | undefined): string {
  if (key === null) return UNATTRIBUTED[groupBy];
  if (groupBy === "brand") return brandName(key) ?? key;
  if (groupBy === "requester") return REQUESTER[key] ?? key;
  if (groupBy === "agent") {
    // "d10.data_analyst@1" → "Data analyst (version 1)", as the AI team page names it.
    const [id, version] = key.split("@");
    return version ? `${agentName(id!)} (version ${version})` : agentName(key);
  }
  // The AI team page's name for the department ("Website and search", not "Website seo").
  if (groupBy === "department") return departmentName(key);
  if (groupBy === "task_type" || groupBy === "workflow") return snakeWords(key);
  if (groupBy === "model") return modelLabel(key);
  if (groupBy === "day") return /^\d{4}-\d{2}-\d{2}$/.test(key) ? formatDay(key) : key;
  return key;
}

/** "weekly_review" → "Weekly review", "seo_audit" → "SEO audit". */
function snakeWords(key: string): string {
  const words = key
    .split("_")
    .map((w) => ACRONYMS[w] ?? w)
    .join(" ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** The companies behind the AI models, as people know them; "fake" is the test stand-in. */
const PROVIDERS: Record<string, string> = {
  anthropic: "Anthropic",
  openai: "OpenAI",
  google: "Google",
  gemini: "Google",
  bedrock: "Amazon Bedrock",
  vertex: "Google Vertex AI",
  azure: "Microsoft Azure",
  mistral: "Mistral",
  fake: "test stand-in",
};

/** "anthropic/claude-sonnet-4" → "claude-sonnet-4 (Anthropic)": the model without its provider prefix. */
export function modelLabel(key: string): string {
  const slash = key.indexOf("/");
  if (slash <= 0) return key;
  const provider = key.slice(0, slash);
  const model = key.slice(slash + 1);
  return `${model} (${PROVIDERS[provider] ?? provider})`;
}

const NANOS = 9;

/** Exact decimal string of `nanos` billionths: 12_345_678 → "0.012345678". */
export function nanosToDecimal(nanos: number): string {
  const negative = nanos < 0;
  const raw = BigInt(Math.abs(Math.trunc(nanos))).toString().padStart(NANOS + 1, "0");
  const decimal = `${raw.slice(0, -NANOS)}.${raw.slice(-NANOS)}`.replace(/\.?0+$/, "");
  return `${negative ? "-" : ""}${decimal}`;
}

/**
 * Model costs are often fractions of a cent, so they show up to four decimals:
 * 12_345_678 USD nanos → "$0.0123". A cost too small to show reads "< $0.0001", never "$0.00".
 */
export function formatNanos(nanos: number, currency: string, locale = moneyLocale(currency)): string {
  const format = (value: string) =>
    new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
      minimumFractionDigits: 2,
      maximumFractionDigits: 4,
      // Intl formats decimal strings exactly (no float conversion).
    }).format(value as unknown as number);
  if (nanos > 0 && nanos < 50_000) return `< ${format("0.0001")}`;
  return format(nanosToDecimal(nanos));
}

/** A line's share of its currency's total, to one decimal: "12.3%". Integer arithmetic. */
export function share(part: number, total: number): string {
  if (total <= 0) return "–";
  const tenths = (BigInt(Math.trunc(part)) * 1000n + BigInt(Math.trunc(total)) / 2n) / BigInt(Math.trunc(total));
  return `${tenths / 10n}.${tenths % 10n}%`;
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
const MAX_DAYS = 366;
const iso = (d: Date): string => d.toISOString().slice(0, 10);

/** The calendar month so far, in UTC (quotas reset on UTC month boundaries too). */
export function monthToDate(today: Date): { start: string; end: string } {
  return { start: iso(new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), 1))), end: iso(today) };
}

/** The earliest year a cost period may start in (the API refuses earlier ones). */
const FIRST_YEAR = 2000;

function day(value: string | undefined): Date | null {
  if (!value || !ISO_DAY.test(value)) return null;
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(parsed.getTime()) || iso(parsed) !== value ? null : parsed;
}

export type CostQuery = {
  start: string;
  end: string;
  groupBy: GroupBy;
  scope: "brand" | "organization";
  /** Set when the requested period could not be used and the default was shown instead. */
  problem: string | null;
};

/** Reads the page's search parameters, falling back to this month by department. */
export function costQuery(
  params: { start?: string; end?: string; group_by?: string; scope?: string },
  today: Date,
): CostQuery {
  const groupBy = (GROUPS as readonly string[]).includes(params.group_by ?? "")
    ? (params.group_by as GroupBy)
    : "department";
  const scope = params.scope === "organization" ? "organization" : "brand";
  const fallback = monthToDate(today);
  if (params.start === undefined && params.end === undefined) return { ...fallback, groupBy, scope, problem: null };
  const start = day(params.start);
  const end = day(params.end);
  let problem: string | null = null;
  if (!start || !end) problem = "Enter both dates as calendar days.";
  else if (end < start) problem = "The period must end on or after its first day.";
  else if ((end.getTime() - start.getTime()) / 86_400_000 >= MAX_DAYS) problem = `Choose a period of at most ${MAX_DAYS} days.`;
  // A day such as 9999-12-31 broke the report (bug t6-3); costs exist only up to today.
  else if (end.getTime() > today.getTime() + 86_400_000) problem = "Choose dates up to today.";
  else if (start.getUTCFullYear() < FIRST_YEAR) problem = `Choose dates from ${FIRST_YEAR} on.`;
  if (problem) return { ...fallback, groupBy, scope, problem: `${problem} Showing this month instead.` };
  return { start: params.start!, end: params.end!, groupBy, scope, problem: null };
}

/**
 * An estimate in whole cents (half a cent and up rounds up): 45_320_600_000 USD nanos →
 * "$45.33". Something below half a cent reads "< $0.01", never "$0.00".
 */
export function formatEstimateNanos(nanos: number, currency: string, locale = moneyLocale(currency)): string {
  const format = (value: string) =>
    new Intl.NumberFormat(locale, { style: "currency", currency, minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(
      value as unknown as number,
    );
  const cents = (BigInt(Math.trunc(nanos)) + 5_000_000n) / 10_000_000n;
  if (nanos > 0 && cents === 0n) return `< ${format("0.01")}`;
  const raw = cents.toString().padStart(3, "0");
  return format(`${raw.slice(0, -2)}.${raw.slice(-2)}`);
}
