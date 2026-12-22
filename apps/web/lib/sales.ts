/**
 * Sales: the orders and leads a brand's own systems send (backlog 7.6.1). These are the
 * first-party numbers sales totals come from. Every amount is integer minor units with its
 * currency; totals in different currencies are shown side by side, never added.
 */
import type { Schemas } from "@mos/api-client";

import { formatMinor } from "./money";
import { dateOnly } from "./when";
import { count } from "@/lib/numbers";

export type Order = Schemas["OrderOut"];
export type Revenue = Schemas["RevenueOut"];
export type IngestionKey = Schemas["IngestionKeyOut"];
export type ImportResult = Schemas["SalesImportOut"];

export type Realm = "live" | "demo";
export const realmOf = (value: string | string[] | undefined): Realm =>
  (Array.isArray(value) ? value[0] : value) === "demo" ? "demo" : "live";

/** "₹12,499.00 from 3 orders, ₹1,000.00 refunded". */
export function revenueLine(r: Revenue): string {
  const orders = `${count(r.orders)} ${r.orders === 1 ? "order" : "orders"}`;
  const refunded = r.refunded_minor ? `, ${formatMinor(r.refunded_minor, r.currency)} refunded` : "";
  return `${formatMinor(r.net_minor, r.currency)} from ${orders}${refunded}`;
}

/** The margin, or why it is not shown: unknown is never zero. */
export function marginLine(r: Revenue): string {
  if (r.margin_minor !== null && r.margin_minor !== undefined) return formatMinor(r.margin_minor, r.currency);
  if (r.orders_with_margin === 0) return "Not given";
  return `Not given for every order (${r.orders_with_margin} of ${r.orders} have one)`;
}

/** A key's state in words. */
export function keyState(k: IngestionKey, now: Date = new Date()): string {
  if (k.status === "active") return "In use";
  if (k.usable && k.usable_until) {
    const hours = Math.max(0, Math.ceil((new Date(k.usable_until).getTime() - now.getTime()) / 3_600_000));
    return `Replaced: still accepted for ${hours} more ${hours === 1 ? "hour" : "hours"}`;
  }
  return "Stopped";
}

/** What an import did, row by row where something was refused. */
export function importDetails(r: ImportResult): string[] {
  return [
    `${r.created} added, ${r.duplicate} already here, ${r.updated} with new refunds.`,
    ...(r.ignored_columns.length ? [`Columns not read: ${r.ignored_columns.join(", ")}.`] : []),
    ...r.invalid.map((p) => `Line ${p.line} skipped: ${p.reason}.`),
    ...(r.invalid_count > r.invalid.length ? [`And ${r.invalid_count - r.invalid.length} more rows skipped.`] : []),
  ];
}

export type Attribution = Schemas["AttributionOut"];
export type Credit = Schemas["CreditOut"];
export type AttributionModel = Attribution["model"];

/** Plain names, with the platform term on hover. */
export const MODELS: readonly { key: AttributionModel; label: string; title: string }[] = [
  { key: "last_touch", label: "Last visit", title: "Last-touch attribution: the whole order goes to the last tagged visit before it" },
  { key: "first_touch", label: "First visit", title: "First-touch attribution: the whole order goes to the first tagged visit" },
  {
    key: "linear",
    label: "Shared equally",
    title: "Linear attribution: each tagged visit gets an equal share; shown only when enough orders have visits",
  },
];

export const modelOf = (value: string | string[] | undefined): AttributionModel => {
  const v = Array.isArray(value) ? value[0] : value;
  return MODELS.find((m) => m.key === v)?.key ?? "last_touch";
};

const SOURCES: Record<string, string> = {
  google_ads: "Google Ads",
  meta_ads: "Meta Ads",
  whatsapp: "WhatsApp",
  untagged: "Visits without our tags",
};

/** Where a credit went, in words: a channel, or "No visit recorded" for orders without one. */
export function sourceLabel(key: string | null): string {
  if (key === null) return "No visit recorded";
  if (SOURCES[key]) return SOURCES[key];
  const spaced = key.replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/** "12 of 40 orders (30%) have a visit we can trace". */
export function coverageLine(a: Attribution): string {
  if (a.orders === 0) return "No orders in this period.";
  const pct = a.coverage_percent === null ? "" : ` (${count(Number(a.coverage_percent))}%)`;
  return `${count(a.orders_with_touchpoints)} of ${count(a.orders)} ${a.orders === 1 ? "order" : "orders"}${pct} ${a.orders_with_touchpoints === 1 ? "has" : "have"} a visit we can trace.`;
}

/** "₹1,200.00 credited, from 3 orders". */
export function creditLine(c: Credit): string {
  return `${formatMinor(c.credited_minor, c.currency)} credited, from ${count(c.orders)} ${c.orders === 1 ? "order" : "orders"}`;
}

/** An order's own reference as people know it: a payment link's order shows its link code
 * and the payment's reference, not the stored "paylink:<code>:<reference>" key. */
export function orderRef(externalId: string, source: string): string {
  if (source !== "paylink") return externalId;
  const [, code, ...rest] = externalId.split(":");
  const reference = rest.join(":");
  return code && reference ? `Link ${code}, payment ${reference}` : externalId;
}

/**
 * The days the totals count, in the brand's zone: "22 Nov 2026 – 21 Dec 2026. Full days
 * only: today is not counted yet." The report's `end` is the start of the day after the last.
 */
export function periodLine(r: { start: string; end: string }, timeZone: string, now: Date = new Date()): string {
  const lastMoment = new Date(new Date(r.end).getTime() - 1);
  const days = `${dateOnly(r.start, timeZone)} – ${dateOnly(lastMoment.toISOString(), timeZone)}`;
  return lastMoment < now ? `${days}. Full days only: today is not counted yet.` : `${days}.`;
}
