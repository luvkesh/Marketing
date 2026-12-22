/**
 * A site change's page before and after it went live (backlog 6.3.2): the site's Search
 * Console and Analytics accounts, and two equal windows put side by side, never as a cause.
 */
import type { Schemas } from "@mos/api-client";

import { plainReason } from "./comparisons";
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
  return { text: missingText(v.reason), available: false };
}

/**
 * Why a window has no number, in plain words: the measurement engine's reasons name its
 * inputs ("missing input: page_clicks (1 of 28 rows)"), and a person never sees those keys.
 */
export function missingText(reason: string | null | undefined): string {
  const m = reason?.match(/^missing input: \S+ \((\d+) of (\d+) rows\)$/);
  if (m) {
    const [, missing, all] = m;
    return `Not enough data yet: ${missing} of these ${all} days ${missing === "1" ? "has" : "have"} no numbers.`;
  }
  if (!reason) return "Not available.";
  return /\b[a-z]+_[a-z0-9_]+\b/.test(reason) ? "Not available for these days." : plainReason(reason);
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

/**
 * The brand's page numbers accounts that are not offered for a site, each with why: the API
 * offers only those whose property is the site's address (a Search Console property of
 * another site, or an ID that is not an address, reads none of its pages).
 */
export function cannotRead(
  found: SitePageAccounts,
  accounts: readonly { id: string; platform: string; display_name: string; account_ref: string; status: string; data_realm: string }[],
  connectors: readonly { platform: string; page_numbers?: boolean }[],
  site: { domain: string; data_realm: string },
): { id: string; display_name: string; platform: string; reason: string }[] {
  const readers = new Set(connectors.filter((c) => c.page_numbers).map((c) => c.platform));
  const shown = new Set([...found.accounts, ...found.choices].map((a) => a.id));
  return accounts
    .filter((a) => readers.has(a.platform) && a.status !== "revoked" && !shown.has(a.id))
    .map((a) => ({
      id: a.id,
      display_name: a.display_name,
      platform: a.platform,
      reason:
        a.data_realm !== site.data_realm
          ? a.data_realm === "demo"
            ? "It has demo numbers, and this site is real."
            : "It has real numbers, and this site is a demo."
          : `It reads “${a.account_ref}”, not this site's address (${site.domain}).`,
    }));
}
