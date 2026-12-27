/**
 * A number against the same number in the period before (results overview, money
 * comparisons). The API works out every change (`compare@1`); this file only words it:
 * which way it went, whether that is good for the number, and the figure's plain name.
 */
import type { Schemas } from "@mos/api-client";

import { formatMetric } from "./metrics";
import { minorToDecimal } from "./money";
import { modelName, symbolOf, type Value } from "./commercial";
import { moneyValue } from "./payment-links";
import { sourceLabel } from "./sales";

// The generated types with each MetricValue loosened to what the pages read (`period` is
// typed more loosely by the client than by the schema).
type Loose<T, K extends keyof T> = Omit<T, K> & { [P in K]: Value };
export type CompareRow = Loose<Schemas["CompareRowOut"], "now" | "before" | "change">;
export type Compared = Omit<Schemas["CommercialCompareOut"], "rows"> & { rows: CompareRow[] };
export type CampaignLine = Loose<Schemas["CampaignMoneyLineOut"], "spend" | "sales" | "roas" | "profit">;
export type CampaignMoney = Omit<Schemas["CampaignMoneyOut"], "lines"> & { lines: CampaignLine[] };
/** What the Money page shows beside the comparison (`/commercial`), as the CSV writes it. */
export interface MoneySummary {
  data_realm: string;
  /** The window's currencies, for the "₹1" in the labels. */
  currencies?: string[];
  spend: { currency: string; confirmed_minor: number; estimated_minor: number; value?: { notes?: string[] } }[];
  ai_cost: { currency: string; cost_minor: number; calls: number }[];
  /** AI cost per new customer, when AI is billed in another currency than the ads. */
  cac_ai?: CsvValue | null;
  customers: { new: number; returning: number; orders_without_customer: number };
  roas: { model: string; by_channel: { channel: string; value: CsvValue }[] }[];
}

/** Money from payment links on the Money page (`/payment-links-summary`); real numbers only. */
export interface LinksSummary {
  payments: number;
  /** In minor units, as the API gives it. */
  received: CsvValue;
  links: { name: string; code: string; payments: number; received: CsvValue }[];
}

/** The note the API puts on spend and every figure divided by it when spend covers only some days. */
export const SPEND_COVERAGE = "Ad spend covers ";

/** "Ad spend covers 30 of 90 days only: ...", or null when spend covers every day (or none). */
export function spendCoverage(spend: { value?: { notes?: string[] | null } }[]): string | null {
  for (const s of spend) {
    const found = (s.value?.notes ?? []).find((n) => n.startsWith(SPEND_COVERAGE));
    if (found) return found;
  }
  return null;
}

/** The note that says why no sale could be credited to a campaign under this way of crediting. */
export const CREDIT_BLOCKED = "No sale can be credited to a campaign this way: ";

export const creditBlocked = (found: Pick<CampaignMoney, "notes">): string | null =>
  found.notes.find((n) => n.startsWith(CREDIT_BLOCKED)) ?? null;

interface ChangeLike {
  change: { status: string; value?: string | null; reason?: string | null };
  movement: "up" | "down" | "flat" | "unknown";
  better?: boolean | null;
}

export type ChangeTone = "success" | "danger" | "neutral";

/** "Up 50%", "Down 12.5%", "No change", or "No comparison" when it cannot be said. */
export function changeLabel(c: ChangeLike): string {
  if (c.change.status !== "ok" || c.change.value == null || c.movement === "unknown") return "No comparison";
  if (c.movement === "flat") return "No change";
  const n = c.change.value.replace(/^-/, "").replace(/\.0$/, "");
  return `${c.movement === "up" ? "Up" : "Down"} ${formatMetric(n, "percent", null)}`;
}

/** Green when the number moved its better way, red when worse, grey when neither. */
export function changeTone(c: ChangeLike): ChangeTone {
  if (c.better === true) return "success";
  if (c.better === false) return "danger";
  return "neutral";
}

/** What a coloured change means, in words, for screen readers and hover. */
export function changeMeaning(c: ChangeLike): string {
  if (c.change.status !== "ok") return c.change.reason ?? "There is nothing to compare.";
  if (c.better === true) return "A good move for this number.";
  if (c.better === false) return "A move the wrong way for this number.";
  return c.movement === "flat" ? "The same as the period before." : "Neither good nor bad by itself.";
}

/** "↑", "↓" or "→": the arrow beside the words (never colour alone). */
export function arrow(c: ChangeLike): string {
  if (c.change.status !== "ok") return "";
  return c.movement === "up" ? "↑" : c.movement === "down" ? "↓" : "→";
}

/** A money figure's plain name, in its own currency's sign (the org's currency when none is in the rows). */
export function rowLabel(row: Pick<CompareRow, "kind" | "key" | "currency">, currencies: string[], fallback = "INR"): string {
  const sign = symbolOf(currencies.length === 1 ? currencies[0]! : fallback);
  const cur = row.currency ? ` (${row.currency})` : "";
  switch (row.kind) {
    case "sales":
      return `Sales after refunds${cur}`;
    case "orders":
      // A count of orders: its currency is which sales they are, not a unit of the number.
      return row.currency && currencies.length > 1 ? `Orders in ${row.currency}` : "Orders";
    case "spend":
      return `Ad spend${cur}`;
    case "ai":
      return `AI use${cur}`;
    case "mer":
      return `Sales for every ${sign}1 of all marketing`;
    case "cac":
      return "Cost to win a new customer";
    case "contribution":
      return "Left after costs";
    case "roas":
      return `Sales for every ${sign}1 spent on ads (${modelName(row.key.split(":")[1])})`;
  }
}

/** The currencies a comparison's rows are in, for the labels' sign. */
export const currenciesOf = (rows: { currency?: string | null }[]): string[] =>
  [...new Set(rows.map((r) => r.currency).filter((c): c is string => !!c))].sort();

/** A campaign line's name: its own, or what the spend of ads in no campaign is called. */
export function campaignName(line: Pick<CampaignLine, "campaign_id" | "name">): string {
  return line.campaign_id ? line.name || "A campaign without a name" : "Ads not in a campaign";
}

export const channelsLine = (line: Pick<CampaignLine, "channels">): string =>
  line.channels.length ? line.channels.map(sourceLabel).join(", ") : "No ads spent for it";

/** The engine's reasons for a missing number, in plain words; others are already plain. */
export function plainReason(reason: string | null | undefined): string {
  if (!reason) return "Not available for these days.";
  if (reason.startsWith("missing input:")) return "Not every account sent what this number needs for these days.";
  if (reason === "no data for this scope and period") return "No readings for these days.";
  if (/not combined across channels/.test(reason)) return "This number is only shown one channel at a time.";
  if (reason.startsWith("required context missing")) return "Choose how sales are credited.";
  return reason.charAt(0).toUpperCase() + reason.slice(1);
}

// --- CSV ---------------------------------------------------------------------------------------

interface CsvValue {
  status: string;
  value?: string | null;
  unit: string;
  currency?: string | null;
  classification: string;
  reason?: string | null;
}

/**
 * One field, quoted when it needs it; a leading =, +, -, @, tab or carriage return is kept as
 * text (no formulas). Only a value that is wholly a number ("-180.00") stays as it is: text that
 * merely starts like one ("-2+3+cmd|...") is still a formula to a spreadsheet.
 */
export function csvField(value: string): string {
  const safe = /^[=+\-@\t\r]/.test(value) && !/^-?\d+(\.\d+)?$/.test(value) ? `'${value}` : value;
  return /[",\n\r]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

const csvLine = (fields: string[]) => fields.map(csvField).join(",");
const plainValue = (v: CsvValue) => (v.status === "ok" && v.value != null ? v.value : "");
const why = (v: CsvValue) => (v.status === "ok" ? "" : plainReason(v.reason));
const realmWord = (realm: string) => (realm === "demo" ? "sample" : "real");

/**
 * Why a compared figure is missing, naming the period: the one before may be the missing one.
 * With both there, why the change in percent is missing (the period before was zero).
 */
export function whyMissing(now: CsvValue, before: CsvValue, change?: Pick<CsvValue, "status" | "reason">): string {
  const a = why(now);
  const b = why(before);
  if (a && b) return a === b ? `Both periods: ${a}` : `These days: ${a} / Before: ${b}`;
  if (a) return `These days: ${a}`;
  if (b) return `Before: ${b}`;
  return change && change.status !== "ok" ? `Change: ${plainReason(change.reason)}` : "";
}

/**
 * The Money page as a spreadsheet: every figure against the period before, then money per
 * campaign. Numbers are the API's decimal strings, unformatted; an unavailable one is an
 * empty cell with its reason beside it, never 0.
 */
export function moneyCsv(
  compared: Compared,
  campaigns: CampaignMoney,
  fallback = "INR",
  summary?: MoneySummary,
  links?: LinksSummary | null,
): string {
  const currencies = currenciesOf(compared.rows);
  const out = [
    csvLine([
      "section",
      "figure",
      "currency",
      `${compared.first_day} to ${compared.last_day}`,
      `${compared.before_first_day} to ${compared.before_last_day}`,
      "change_percent",
      "kind_of_number",
      "why_missing",
      "data",
    ]),
  ];
  for (const r of compared.rows) {
    out.push(
      csvLine([
        "compared",
        rowLabel(r, currencies, fallback),
        // A count of orders has no currency of its own.
        r.kind === "orders" ? "" : (r.currency ?? r.now.currency ?? ""),
        plainValue(r.now),
        plainValue(r.before),
        plainValue(r.change),
        r.now.classification,
        whyMissing(r.now, r.before, r.change),
        realmWord(compared.data_realm),
      ]),
    );
  }
  if (summary && !compared.rows.some((r) => r.kind === "sales")) {
    // The page still shows the row, empty, when there are no orders: so does the file.
    const reason = "No orders from your own shop in either period.";
    out.push(csvLine(["compared", "Sales after refunds", "", "", "", "", "unavailable", `Both periods: ${reason}`, realmWord(compared.data_realm)]));
  }
  out.push("");
  out.push(
    csvLine([
      "section",
      "campaign",
      "currency",
      "ad_spend",
      "sales_credited",
      "sales_per_1_of_ads",
      "profit_after_ad_spend",
      "orders_credited",
      "credited_by",
      "why_missing",
      "data",
    ]),
  );
  for (const l of campaigns.lines) {
    out.push(
      csvLine([
        "by_campaign",
        campaignName(l),
        l.currency,
        plainValue(l.spend),
        plainValue(l.sales),
        plainValue(l.roas),
        plainValue(l.profit),
        String(l.orders),
        modelName(campaigns.model),
        [...new Set([why(l.spend), why(l.sales), why(l.roas), why(l.profit)].filter(Boolean))].join(" / "),
        realmWord(campaigns.data_realm),
      ]),
    );
  }
  const blocked = creditBlocked(campaigns);
  if (blocked && campaigns.lines.length === 0) {
    // The page says why the list is empty: so does the file, never an empty section.
    out.push(csvLine(["by_campaign", "", "", "", "", "", "", "", modelName(campaigns.model), blocked, realmWord(campaigns.data_realm)]));
  }
  if (summary) out.push("", ...summaryLines(summary, campaigns.model, fallback));
  if (links) out.push("", ...linkLines(links, realmWord(campaigns.data_realm)));
  return `${out.join("\r\n")}\r\n`;
}

/**
 * The rest of the Money page: sales for every 1 spent per ad channel (the model the campaigns
 * use), spend confirmed and still an estimate, AI use, and customers. Amounts in major units.
 */
function summaryLines(s: MoneySummary, model: string, fallback = "INR"): string[] {
  const data = realmWord(s.data_realm);
  // The same sign as the page's "Sales for every ₹1" labels.
  const sign = symbolOf(s.currencies?.length === 1 ? s.currencies[0]! : fallback);
  const out = [csvLine(["section", "figure", "currency", "value", "kind_of_number", "why_missing", "data"])];
  const roas = s.roas.find((r) => r.model === model);
  for (const c of roas?.by_channel ?? []) {
    out.push(
      csvLine([
        "roas_by_channel",
        `Sales for every ${sign}1 spent on ${sourceLabel(c.channel)} (${modelName(model)})`,
        "",
        plainValue(c.value),
        c.value.classification,
        why(c.value),
        data,
      ]),
    );
  }
  const partly = spendCoverage(s.spend);
  if (partly) out.push(csvLine(["spend_days", "Days with ad spend readings", "", "", "note", partly, data]));
  for (const l of s.spend) {
    out.push(csvLine(["spend_split", "Ad spend confirmed", l.currency, minorToDecimal(l.confirmed_minor, l.currency), "measured", "", data]));
    out.push(
      csvLine(["spend_split", "Ad spend still an estimate", l.currency, minorToDecimal(l.estimated_minor, l.currency), "estimated", "", data]),
    );
  }
  if (s.ai_cost.length === 0) {
    // Sample numbers count no AI use: the AI cost is real money, kept out of sample data.
    out.push(csvLine(["ai_use", "AI cost", "", "", "unavailable", s.data_realm === "demo" ? "Sample numbers count no AI use." : "No AI use was recorded in these days.", data]));
  }
  for (const a of s.ai_cost) {
    out.push(csvLine(["ai_use", "AI cost", a.currency, minorToDecimal(a.cost_minor, a.currency), "calculated", "", data]));
    out.push(csvLine(["ai_use", "AI requests", "", String(a.calls), "measured", "", data]));
  }
  if (s.cac_ai) {
    out.push(
      csvLine(["ai_use", "AI cost to win a new customer", s.cac_ai.currency ?? "", plainValue(s.cac_ai), s.cac_ai.classification, why(s.cac_ai), data]),
    );
  }
  const c = s.customers;
  if (c.new + c.returning + c.orders_without_customer === 0) {
    out.push(csvLine(["customers", "Customers", "", "", "unavailable", "No orders in these days.", data]));
  } else {
    out.push(csvLine(["customers", "New customers", "", String(c.new), "measured", "", data]));
    out.push(csvLine(["customers", "Returning customers", "", String(c.returning), "measured", "", data]));
    out.push(csvLine(["customers", "Orders that name no customer", "", String(c.orders_without_customer), "measured", "", data]));
  }
  return out;
}

/** Money from payment links, as the Money page shows it: already inside the sales above. */
function linkLines(l: LinksSummary, data: string): string[] {
  const major = (v: CsvValue) => (v.status === "ok" ? (moneyValue(v.value, v.currency) ?? "") : "");
  const out = [csvLine(["section", "figure", "currency", "value", "payments", "kind_of_number", "why_missing", "data"])];
  out.push(
    csvLine([
      "payment_links",
      "Received through links (already in sales)",
      l.received.currency ?? "",
      major(l.received),
      String(l.payments),
      l.received.classification,
      why(l.received),
      data,
    ]),
  );
  for (const link of l.links) {
    out.push(
      csvLine([
        "payment_links",
        `${link.name} (${link.code})`,
        link.received.currency ?? "",
        major(link.received),
        String(link.payments),
        link.received.classification,
        why(link.received),
        data,
      ]),
    );
  }
  return out;
}

/**
 * How long to draw "now" and "before" as bars (percent of the larger): only for two numbers
 * that are both there and not negative. A drawing aid, not a number shown.
 */
export function shares(
  now: { status: string; value?: string | null },
  before: { status: string; value?: string | null },
): { now: number; before: number } | null {
  if (now.status !== "ok" || before.status !== "ok" || now.value == null || before.value == null) return null;
  const a = Number(now.value);
  const b = Number(before.value);
  if (!Number.isFinite(a) || !Number.isFinite(b) || a < 0 || b < 0 || Math.max(a, b) === 0) return null;
  const top = Math.max(a, b);
  return { now: Math.round((a / top) * 100), before: Math.round((b / top) * 100) };
}
