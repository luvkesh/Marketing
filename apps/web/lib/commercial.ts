/**
 * Money: ad spend, the brand's own sales and the ratios between them (backlog 7.7.1). Every
 * number arrives as a MetricValue naming its model and window; the page shows both beside
 * it. Labels are plain words with the marketer's term on hover (ROAS, MER, CAC).
 */
import type { Schemas } from "@mos/api-client";

import { formatMinor, moneyLocale } from "./money";
import { MODELS } from "./sales";
import { count, countOf } from "@/lib/numbers";

export type Commercial = Schemas["CommercialOut"];
/** The MetricValue fields the page reads (the generated type, loosened for what `data` returns). */
export interface Value {
  value: string | null;
  status: string;
  unit: string;
  currency?: string | null;
  classification: string;
  reason?: string | null;
  provisional?: boolean;
  data_realm?: string | null;
  notes?: string[];
  context?: Record<string, string>;
  period?: readonly string[] | null;
}

export const WINDOWS = [7, 30, 90] as const;
export type WindowDays = (typeof WINDOWS)[number];

export const windowOf = (value: string | string[] | undefined): WindowDays => {
  const n = Number(Array.isArray(value) ? value[0] : value);
  return (WINDOWS as readonly number[]).includes(n) ? (n as WindowDays) : 30;
};

/** "₹" for INR, "$" for USD: the currency's own sign, else its code. */
export function symbolOf(currency: string, locale = moneyLocale(currency)): string {
  const part = new Intl.NumberFormat(locale, { style: "currency", currency, currencyDisplay: "narrowSymbol" })
    .formatToParts(1)
    .find((p) => p.type === "currency");
  return part?.value ?? currency;
}

/**
 * The plain labels, in the window's one currency. With none to go by (no spend or sales
 * yet, or more than one currency) they use ``fallback``, the organization's own currency.
 */
export function labels(
  c: Pick<Commercial, "currencies">,
  fallback = "INR",
): {
  roas: string;
  mer: string;
  cac: string;
  cacAi: string;
  ai: string;
  contribution: string;
} {
  const sign = symbolOf(c.currencies.length === 1 ? c.currencies[0]! : fallback);
  return {
    roas: `Sales for every ${sign}1 spent on ads`,
    mer: `Sales for every ${sign}1 of all marketing`,
    cac: "Cost to win a new customer",
    cacAi: "AI cost to win a new customer",
    ai: "AI use",
    contribution: "Left after costs",
  };
}

const MONTH = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const day = (iso: string) => MONTH.format(new Date(`${iso}T00:00:00Z`));

/** "6 Dec 2026 – 12 Dec 2026 (Asia/Kolkata)". */
export function windowLine(c: Pick<Commercial, "first_day" | "last_day" | "time_zone">): string {
  return `${day(c.first_day)} – ${day(c.last_day)} (${c.time_zone})`;
}

/** A model's plain name: the attribution model's, or what the value is counted from. */
export function modelName(model: string | undefined): string {
  const found = MODELS.find((m) => m.key === model);
  if (found) return found.label;
  if (!model) return "Not named";
  if (model.startsWith("none")) return "All your own sales";
  return model.charAt(0).toUpperCase() + model.slice(1);
}

/** The line under every number: its model and window, as the value itself names them. */
export function provenance(v: Value): string {
  const parts = [modelName(v.context?.model)];
  if (v.context?.attribution_window) parts.push(`visits up to ${v.context.attribution_window}`);
  const [first, last] = v.period ?? [];
  if (first && last) parts.push(`${day(first)} – ${day(last)}`);
  return parts.join(" · ");
}

/** "₹300.00 confirmed, ₹100.00 still an estimate". */
export function spendSplit(s: { currency: string; confirmed_minor: number; estimated_minor: number }): string {
  const confirmed = `${formatMinor(s.confirmed_minor, s.currency)} confirmed`;
  return s.estimated_minor ? `${confirmed}, ${formatMinor(s.estimated_minor, s.currency)} still an estimate` : confirmed;
}

/** "$2.50 for 12 AI requests": what the brand's AI use cost, per currency. */
export function aiLine(a: { currency: string; cost_minor: number; calls: number }): string {
  const n = count(a.calls);
  return `${formatMinor(a.cost_minor, a.currency)} for ${n} AI ${a.calls === 1 ? "request" : "requests"}`;
}

/** "1 new, 3 returning" with orders that name no customer, if any; with no orders, says so. */
export function customersLine(c: Commercial["customers"]): string {
  // No orders at all: missing, not "0 new, 0 returning".
  if (c.new + c.returning + c.orders_without_customer === 0) return "not known, no orders in these days";
  const base = `${count(c.new)} new, ${count(c.returning)} returning`;
  const without = c.orders_without_customer;
  if (!without) return base;
  return `${base}; ${countOf(without, "order")} ${without === 1 ? "names" : "name"} no customer`;
}
