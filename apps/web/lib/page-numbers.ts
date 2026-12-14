/**
 * A site change's page before and after it went live (backlog 6.3.2): the site's Search
 * Console and Analytics accounts, and two equal windows put side by side, never as a cause.
 */
import type { Schemas } from "@mos/api-client";

import { formatMetric } from "./metrics";

export type PageAccount = Schemas["PageAccountOut"];
export type SitePageAccounts = Schemas["SitePageAccountsOut"];
type Value = Pick<Schemas["MetricValue"], "status" | "value" | "unit" | "currency" | "reason" | "provisional">;
type Window = { start: string; end: string };

// Structural, so the API's answer (whose MetricValue period is a pair) fits as it is.
export interface PageNumber {
  kpi: string;
  name: string;
  before: Value;
  after: Value;
  before_days_read: number;
  after_days_read: number;
}

export interface AccountNumbers {
  account_id: string;
  platform: string;
  display_name: string;
  data_realm: string;
  page: string | null;
  reason: string | null;
  values: PageNumber[];
}

export interface ChangeNumbers {
  window_days: number;
  went_live_on: string | null;
  before: Window | null;
  after: Window | null;
  statement: string;
  reason: string | null;
  accounts: AccountNumbers[];
}

/** Who may choose the accounts that read a site's pages (data.manage). */
export const DATA_ROLES = ["owner", "admin", "analyst"];

const DAY = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

/** "2026-11-04" → "4 Nov 2026" (a calendar day, not a moment). */
export function dayLabel(day: string): string {
  return DAY.format(new Date(`${day}T00:00:00Z`));
}

/** "14 Oct 2026 to 10 Nov 2026". */
export function windowLabel(w: Window | null | undefined): string {
  return w ? `${dayLabel(w.start)} to ${dayLabel(w.end)}` : "";
}

/** A window's value in its unit, or why there is none. */
export function windowValue(v: Value): { text: string; available: boolean } {
  if (v.status === "ok" && v.value !== null && v.value !== undefined) {
    const text = formatMetric(v.value, v.unit, v.currency ?? null);
    return { text: v.provisional ? `${text} (may still change)` : text, available: true };
  }
  return { text: v.reason ?? "Not available.", available: false };
}

/** "Reads 3 of 25 pages." */
export function trackedText(a: Pick<PageAccount, "tracked_urls" | "max_tracked">): string {
  const n = a.tracked_urls.length;
  return `Reads ${n} of ${a.max_tracked} page${a.max_tracked === 1 ? "" : "s"}.`;
}

/** The accounts a form may offer: the linked ones first, then the others that could be. */
export function offered(found: SitePageAccounts): { account: PageAccount; linked: boolean }[] {
  const linked = new Set(found.accounts.map((a) => a.id));
  return [
    ...found.accounts.map((account) => ({ account, linked: true })),
    ...found.choices.filter((c) => !linked.has(c.id)).map((account) => ({ account, linked: false })),
  ];
}
