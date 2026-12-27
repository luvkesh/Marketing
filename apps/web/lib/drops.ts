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

/** The brand whose official logo a fix shows instead of its 3D icon (a WhatsApp broadcast). */
export function fixBrand(key: string): string | null {
  return key === "whatsapp" ? "whatsapp" : null;
}

/** Channel keys whose official logo (lib/channel-brands.ts) has another key. */
const CHANNEL_LOGO: Readonly<Record<string, string>> = {
  organic_search: "google",
  google_business: "google",
  meta_ads: "meta",
};

/** The key ChannelLogo draws a drop's channel with: "meta_ads" → "meta", "organic_search" → "google". */
export function channelLogoKey(channel: string): string {
  return CHANNEL_LOGO[channel] ?? channel;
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

/**
 * The heading over the numbers that went the wrong way. A cost that rose is listed too, so
 * the words say "got worse", never "dropped".
 */
export function dropsHeading(count: number): string {
  return count === 1 ? "One number got worse" : `${count} numbers got worse`;
}

/**
 * How the fix screen says the number went its worse way (r3-04): a number where higher is
 * better "fell"; a cost, where lower is better, rose, so it "got worse", as on Results.
 */
export function worseWords(direction: "higher_is_better" | "lower_is_better"): { verb: string; heading: string } {
  return direction === "lower_is_better"
    ? { verb: "got worse", heading: "Where it got worse" }
    : { verb: "fell", heading: "Where it fell" };
}

/** The note beside one listed number: "Worse than the 7 days before" (a cost that rose says so). */
export function dropNote(d: { severity: string; movement: string }, days: number): string {
  const how = d.severity === "big" ? "Much worse" : "Worse";
  const rose = d.movement === "up" ? ": it went up, and lower is better" : "";
  return `${how} than the ${days} days before${rose}`;
}

/** The arrow of a listed number: which way it moved. */
export function dropMark(movement: string): string {
  return movement === "up" ? "↑" : "↓";
}
