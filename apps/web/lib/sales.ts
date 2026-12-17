/**
 * Sales: the orders and leads a brand's own systems send (backlog 7.6.1). These are the
 * first-party numbers sales totals come from. Every amount is integer minor units with its
 * currency; totals in different currencies are shown side by side, never added.
 */
import type { Schemas } from "@mos/api-client";

import { formatMinor } from "./money";

export type Order = Schemas["OrderOut"];
export type Revenue = Schemas["RevenueOut"];
export type IngestionKey = Schemas["IngestionKeyOut"];
export type ImportResult = Schemas["SalesImportOut"];

/** Who may import files and add sample orders (`data.manage`). */
export const IMPORT_ROLES: readonly string[] = ["owner", "admin", "analyst"];
/** Who may make and revoke keys (`ingestion_keys.manage`). */
export const KEY_ROLES: readonly string[] = ["owner"];

export type Realm = "live" | "demo";
export const realmOf = (value: string | string[] | undefined): Realm =>
  (Array.isArray(value) ? value[0] : value) === "demo" ? "demo" : "live";

/** "₹12,499.00 from 3 orders, ₹1,000.00 refunded". */
export function revenueLine(r: Revenue): string {
  const orders = `${r.orders.toLocaleString("en-IN")} ${r.orders === 1 ? "order" : "orders"}`;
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
