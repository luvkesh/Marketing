/**
 * Drops in key numbers and their fixes (owner's video note 10). The API finds every drop and
 * picks every fix (`dips@1`, a fixed playbook in code); this file only words them for the page:
 * the fix screen's address, each fix's 3D icon and page, and channel names.
 */
import type { Schemas } from "@mos/api-client";

import type { ArtName } from "./art";
import type { Value } from "./commercial";
import { channelName } from "./inbox";

// The generated types with each MetricValue loosened to what the pages read (see comparisons.ts).
export type Drop = Omit<Schemas["DropOut"], "now" | "before" | "change"> & { now: Value; before: Value; change: Value };
export type Drops = Omit<Schemas["DropsOut"], "drops"> & { drops: Drop[] };

/** The fix screen for one number, keeping the Results page's period and real/sample choice. */
export function dropHref(
  org: string,
  brand: string,
  kpi: string,
  opts: { days: number; demo: boolean; channel?: string | null },
): string {
  const q = new URLSearchParams({ days: String(opts.days) });
  if (opts.demo) q.set("sample", "1");
  if (opts.channel) q.set("channel", opts.channel);
  return `/o/${org}/b/${brand}/analytics/drops/${encodeURIComponent(kpi)}?${q.toString()}`;
}

/** Where a fix is done: the brand page the API named, under this brand. */
export function fixHref(org: string, brand: string, page: string): string {
  return `/o/${org}/b/${brand}/${page.replace(/^\/+/, "")}`;
}

/** Each fix's 3D icon. Every fix the API can suggest has one (test/drops.test.ts). */
export const FIX_ART: Readonly<Record<string, ArtName>> = {
  check_data: "plug",
  plan_posts: "calendar",
  new_post: "palette",
  photo_post: "images",
  best_time: "alarm-clock",
  repeat_winner: "star",
  refresh_ads: "megaphone",
  check_budget: "wallet",
  page_test: "flask-conical",
  fix_site: "globe",
  search_queries: "search",
  listing: "building",
  email: "mail",
  whatsapp: "smartphone",
  leads: "magnet",
  reviews: "message-quote",
  inbox: "inbox",
};

export function fixArt(key: string): ArtName {
  return FIX_ART[key] ?? "lightbulb";
}

const CHANNELS: Readonly<Record<string, string>> = {
  website: "Website",
  organic_search: "Google Search",
  email: "Email",
  meta_ads: "Meta ads",
  google_ads: "Google ads",
  google_business: "Google listing",
  simulated: "Sample account",
};

export function channelLabel(channel: string): string {
  return CHANNELS[channel] ?? channelName(channel);
}
