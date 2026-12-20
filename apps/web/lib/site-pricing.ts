/**
 * The landing page's prices: a copy of the approved price list (version 1, approved by the
 * owner 2026-12-19; `apps/api/src/mos/plans/price_list.v1.yaml`). The API's file is the
 * source: `test/site-pricing.test.ts` reads it and fails when a number here differs. Money is
 * whole minor units (paise), before GST. The page says only what is built: paying online is
 * not, so nothing here says "buy now", names a free trial or a yearly price.
 */
export const PRICE_CURRENCY = "INR";
export const GST_BASIS_POINTS = 1800;
export const PACK_VALID_MONTHS = 12;

export interface SitePlan {
  key: string;
  name: string;
  priceMonthMinor: number;
  creditsMonth: number;
  brands: number;
  seats: number;
  postsMonth: number;
  /** One line under the name. */
  line: string;
  /** What this plan adds, in the words of the app's own menu. */
  adds: readonly string[];
  lead?: boolean;
}

export const SITE_PLANS: readonly SitePlan[] = [
  {
    key: "starter",
    name: "Starter",
    priceMonthMinor: 199900,
    creditsMonth: 2000,
    brands: 1,
    seats: 2,
    postsMonth: 30,
    line: "One brand, posting every week.",
    adds: ["Plans, posts, pictures and your calendar", "Website and search upkeep", "Work that runs on a schedule"],
  },
  {
    key: "growth",
    name: "Growth",
    priceMonthMinor: 599900,
    creditsMonth: 6500,
    brands: 3,
    seats: 5,
    postsMonth: 100,
    line: "Campaigns and ads, on top of everything in Starter.",
    adds: ["Email and WhatsApp campaigns", "Ads on Google and Meta", "Competitor watch, review replies and a weekly review"],
    lead: true,
  },
  {
    key: "scale",
    name: "Scale",
    priceMonthMinor: 1499900,
    creditsMonth: 18000,
    brands: 10,
    seats: 15,
    postsMonth: 300,
    line: "Many brands and a bigger team, on top of everything in Growth.",
    adds: ["Custom roles for your team", "Saved reports", "Export of all your data"],
  },
];

export interface SitePack {
  key: string;
  priceMinor: number;
  credits: number;
}

export const SITE_PACKS: readonly SitePack[] = [
  { key: "small", priceMinor: 99900, credits: 1000 },
  { key: "medium", priceMinor: 249900, credits: 2750 },
  { key: "large", priceMinor: 499900, credits: 6000 },
];

/** What a few everyday things cost in credits (the price list's `actions`). */
export const SITE_CREDIT_COSTS: readonly { action: string; label: string; credits: number }[] = [
  { action: "post", label: "A post, written and checked", credits: 60 },
  { action: "image", label: "A picture", credits: 20 },
  { action: "reply", label: "A reply to a customer", credits: 12 },
  { action: "report", label: "A plan, research or weekly review", credits: 60 },
  { action: "video_5s_540p", label: "A 5 second video", credits: 700 },
];

/** "₹1,999": whole rupees in the Indian grouping; paise shown only when there are any. */
export function rupees(minor: number): string {
  const whole = minor % 100 === 0;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: PRICE_CURRENCY,
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: whole ? 0 : 2,
  }).format(minor / 100);
}

/** "6,500" in the Indian grouping. */
export function grouped(n: number): string {
  return new Intl.NumberFormat("en-IN").format(n);
}

/** "18%" from basis points. */
export function gstPercent(): string {
  return `${GST_BASIS_POINTS / 100}%`;
}
