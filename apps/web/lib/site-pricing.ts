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

export interface SiteLine {
  icon: string;
  text: string;
}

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
  /** The plan's 3D picture (public/art/icons). */
  icon: string;
  /** What this plan adds, in the words of the app's own menu, each with its picture. */
  adds: readonly SiteLine[];
  /** The owner's pick to point people at (2026-12-20): shown with a "Popular" tag. */
  popular?: boolean;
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
    icon: "sprout",
    adds: [
      { icon: "notebook-pen", text: "Plans, posts, pictures and your calendar" },
      { icon: "globe", text: "Website and search upkeep" },
      { icon: "alarm-clock", text: "Work that runs on a schedule" },
    ],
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
    icon: "rocket",
    adds: [
      { icon: "mail", text: "Email campaigns, and WhatsApp soon" },
      { icon: "megaphone", text: "Ads on Google and Meta, coming soon" },
      { icon: "binoculars", text: "Competitor watch and a weekly review (review replies soon)" },
    ],
    popular: true,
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
    icon: "building",
    adds: [
      { icon: "key", text: "Custom roles for your team" },
      { icon: "chart-column", text: "Saved reports" },
      { icon: "archive", text: "Export of all your data" },
    ],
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
export const SITE_CREDIT_COSTS: readonly { action: string; icon: string; label: string; credits: number }[] = [
  { action: "post", icon: "notebook-pen", label: "A post, written and checked", credits: 60 },
  { action: "image", icon: "images", label: "A picture", credits: 20 },
  { action: "reply", icon: "message-circle", label: "A reply to a customer", credits: 12 },
  { action: "report", icon: "clipboard-list", label: "A plan, research or weekly review", credits: 60 },
  { action: "video_5s_540p", icon: "clapperboard", label: "A 5 second video", credits: 700 },
];

/**
 * Enterprise is not in the price list: an operator makes a plan for the customer (the back
 * office's custom plans), so the page names no price and no numbers, only that it holds more
 * than Scale.
 */
export const ENTERPRISE: { name: string; icon: string; line: string; adds: readonly SiteLine[] } = {
  name: "Enterprise",
  icon: "handshake",
  line: "For bigger teams. A plan made for you, with everything in Scale.",
  adds: [
    { icon: "coins", text: "More credits every month, sized to your work" },
    { icon: "users", text: "More people and more brands" },
    { icon: "shield-check", text: "Limits and controls set up with you" },
  ],
};

/** Where the Enterprise "Contact us" button writes (the owner's address, 2026-12-20). */
export const ENTERPRISE_CONTACT = "enterprise.sales@autogrowx.com";

/**
 * The address the Enterprise button writes to: `MOS_CONTACT_EMAIL` when a deploy sets a well
 * formed one, the owner's address otherwise.
 */
export function contactEmail(env: Record<string, string | undefined> = process.env): string {
  const value = (env.MOS_CONTACT_EMAIL ?? "").trim();
  return /^[^\s@<>"'?&]+@[^\s@<>"'?&]+\.[a-z]{2,}$/i.test(value) ? value : ENTERPRISE_CONTACT;
}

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

/** Coin geometry shared with scripts/coin-stacks.py, which draws the pictures. */
const COIN = { width: 64, ry: 9, thickness: 7 };

/**
 * One stack of coins for a number of credits (owner, 2026-12-20): a gold coin for every 1,000
 * and a silver coin for every 250, so a bigger plan or pack shows a taller stack. `src` is the
 * picture scripts/coin-stacks.py drew; `height` is its height when shown `width` wide.
 */
export function coinStack(credits: number, width = 44): { gold: number; silver: number; src: string; height: number } {
  let gold = Math.floor(credits / 1000);
  let silver = Math.round((credits % 1000) / 250);
  if (silver === 4) {
    gold += 1;
    silver = 0;
  }
  const drawn = 2 * COIN.ry + (gold + silver) * COIN.thickness + 4;
  return {
    gold,
    silver,
    src: `/art/coins/g${gold}-s${silver}.svg`,
    height: Math.round((drawn * width) / COIN.width),
  };
}
