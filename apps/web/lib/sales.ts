/**
 * Sales: the orders and leads a brand's own systems send (backlog 7.6.1). These are the
 * first-party numbers sales totals come from. Every amount is integer minor units with its
 * currency; totals in different currencies are shown side by side, never added.
 */
import type { Schemas } from "@mos/api-client";

import { formatMinor } from "./money";
import { count } from "@/lib/numbers";
import { dateOnly } from "@/lib/when";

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

/** "22 Nov – 21 Dec 2026": the full days the totals count; the end is exclusive (t5-4, t2-9). */
export function fullDaysLine(startIso: string, endIso: string, timeZone: string): string {
  const last = new Date(new Date(endIso).getTime() - 1).toISOString();
  return `${dateOnly(startIso, timeZone)} – ${dateOnly(last, timeZone)}`;
}

/** "2 customers", or that none is known when no order names one: missing is not zero (t5-10). */
export function customersPart(customers: number): string {
  if (customers === 0) return "customers not known (no order names one)";
  return `${count(customers)} ${customers === 1 ? "customer" : "customers"}`;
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

/**
 * What a credit model means, in one sentence ("Last-touch attribution: the whole order goes
 * to the last tagged visit before it"). Shown as text under a switcher, not only as a hover
 * title: keyboard, touch and screen reader users never get a title.
 */
export function modelMeaning(model: string | undefined): string | null {
  return MODELS.find((m) => m.key === model)?.title ?? null;
}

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
 * and the payment's reference, not the stored "paylink:<code>:<reference>" key, nor the
 * suffix a payment recorded again after an undo gets (":<suffix>"). */
export function orderRef(externalId: string, source: string): string {
  if (source !== "paylink") return externalId;
  const [, code, reference] = externalId.split(":");
  return code && reference ? `Link ${code}, payment ${reference}` : externalId;
}

/** Orders on one page of "Recent orders", and the most the page reads in one go (the API's limit). */
export const ORDERS_PER_PAGE = 50;
export const ORDERS_READ = 500;

/** The page asked for in the address (`?page=2`), 1 when missing or odd. */
export function orderPageOf(value: string | string[] | undefined): number {
  const raw = (Array.isArray(value) ? value[0] : value) ?? "";
  return /^\d{1,2}$/.test(raw) ? Math.min(ORDERS_READ / ORDERS_PER_PAGE, Math.max(1, Number(raw))) : 1;
}

/**
 * One page of the orders read (newest first, at most `ORDERS_READ`), with a line that says
 * which ones are shown out of how many, so the table never quietly stops: "Orders 51 to 100
 * of 237, newest first.", or "of the latest 500" when there may be more than were read.
 */
export function ordersPage<T>(
  rows: readonly T[],
  page: number,
): { shown: T[]; line: string; newer: number | null; older: number | null } {
  const last = Math.max(1, Math.ceil(rows.length / ORDERS_PER_PAGE));
  const at = Math.min(page, last);
  const from = (at - 1) * ORDERS_PER_PAGE;
  const shown = rows.slice(from, from + ORDERS_PER_PAGE);
  const capped = rows.length >= ORDERS_READ;
  const of = capped ? `of the latest ${count(rows.length)}` : `of ${count(rows.length)}`;
  const line =
    rows.length <= ORDERS_PER_PAGE
      ? ""
      : `Orders ${count(from + 1)} to ${count(from + shown.length)} ${of}, newest first.${
          capped && at === last ? " Older orders are not listed here." : ""
        }`;
  return { shown, line, newer: at > 1 ? at - 1 : null, older: at < last ? at + 1 : null };
}
