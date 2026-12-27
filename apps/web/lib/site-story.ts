/**
 * The landing page told as a pitch (owner, 2026-12-20): the problem first, in detail, then the
 * matching fix. "The deeper the problem and the more the user connects to the problem, the more
 * interesting the solution."
 *
 * Honesty rules (tested in test/site-story.test.ts):
 * - The problem may name any channel a business deals with. The fix shows a channel as reached
 *   only where the API's code names it (HUB `where`); a channel it does not reach yet is "Soon".
 * - Figures and quotes come only from public research, each with its publisher, title, date
 *   and a link to where it was read. No made-up testimonials, no customer counts.
 */

export type StoryChannel = {
  name: string;
  /** A key of lib/channel-brands.ts for the official logo, or a 3D picture name. */
  logo?: string;
  icon?: string;
};

/** Where a business's customers are (owner's words, 2026-12-20), with official logos. */
export const EVERYWHERE: StoryChannel[] = [
  { name: "Instagram", logo: "instagram" },
  { name: "Facebook", logo: "facebook" },
  { name: "YouTube", logo: "youtube" },
  { name: "LinkedIn", logo: "linkedin" },
  { name: "Google", logo: "google" },
  { name: "WhatsApp", logo: "whatsapp" },
  { name: "Your website", icon: "globe" },
  { name: "And more", icon: "sparkles" },
];

/** "Every channel demands different content, different timing, ..." (owner, 2026-12-20). */
export const DEMANDS = ["different content", "different timing", "different conversations", "different attention"];

export type Proof = {
  /** The figure or quote, as the source gives it. */
  says: string;
  /** Who said it, when the item is a quote. */
  who?: string;
  publisher: string;
  title: string;
  /** Month the research came out, as YYYY-MM. */
  date: string;
  url: string;
  /** Plain words on who was asked. */
  sample: string;
  /**
   * The round badge: the publisher's or speaker's initials on the publisher's brand colour.
   * Initials, not logos: a company's logo is its trademark and is not ours to redraw.
   */
  badge: { initials: string; color: string };
};

/**
 * Public research, read on 2026-12-20. The wording of each `says` keeps the source's figure
 * as published; only the sentence around it is ours.
 */
export const PROOF: Proof[] = [
  {
    says: "71% of marketers expect demand for content to grow more than five times over by 2027.",
    publisher: "Adobe",
    title: "Content demand research",
    date: "2025-06",
    url: "https://business.adobe.com/blog/71-percent-of-marketers-say-content-demand-to-increase-5x",
    sample: "More than 1,600 marketers",
    badge: { initials: "A", color: "#EB1000" },
  },
  {
    says: "“…marketing spending has stalled at a level that falls short for many CMOs.”",
    who: "Ewan McIntyre, VP Analyst, Gartner",
    publisher: "Gartner",
    title: "2025 CMO Spend Survey",
    date: "2025-05",
    url: "https://www.gartner.com/en/newsroom/press-releases/2025-05-12-gartner-2025-cmo-spend-survey-reveals-marketing-budgets-have-flatlined-at-seven-percent-of-overall-company-revenue",
    sample: "402 CMOs and marketing leaders in North America, the UK and Europe",
    badge: { initials: "EM", color: "#002856" },
  },
];

/**
 * `where` proves the app reaches the channel: the folder under apps/api/src/mos/connectors of a
 * live connector (not a simulated twin) that mos/connectors/registry.py registers
 * (test/site-story.test.ts checks both). A channel with only a simulated twin, or nothing, has
 * `soon` instead, and the page lists it under "Coming soon".
 */
export type HubChannel = {
  name: string;
  logo?: string;
  icon?: string;
  where?: { connector: string };
  soon?: true;
};

/** The fix: AutoGrow X in the middle, every channel branching out (owner, 2026-12-20). */
export const HUB: HubChannel[] = [
  // Instagram and Facebook publish for real once a business signs in with Meta (PR 592).
  { name: "Instagram", logo: "instagram", where: { connector: "instagram" } },
  { name: "Website", icon: "globe", where: { connector: "ga4" } },
  { name: "Facebook", logo: "facebook", where: { connector: "facebook_pages" } },
  { name: "Discord", logo: "discord", where: { connector: "discord" } },
  { name: "Bluesky", logo: "bluesky", where: { connector: "bluesky" } },
  { name: "Telegram", logo: "telegram", where: { connector: "telegram" } },
  { name: "Mastodon", logo: "mastodon", where: { connector: "mastodon" } },
  { name: "Viber", logo: "viber", where: { connector: "viber" } },
  { name: "LINE", logo: "line", where: { connector: "line" } },
  // The rest of the owner's list (2026-12-20) that a business can connect to, each marked
  // "Soon" until a live connector reaches it (YouTube, LinkedIn, X, WhatsApp and Google
  // Business have only simulated twins so far). Left out (owner, 16:44Z: "Remove the options
  // that cannot be a part"): Quora, Signal, Josh, Likee, Tieba, Xiaohongshu, Picsart and Qzone
  // have no way for a business to post; Weibo, Douyin, Kuaishou and QQ need a company in China.
  { name: "YouTube", logo: "youtube", soon: true },
  { name: "LinkedIn", logo: "linkedin", soon: true },
  { name: "X", logo: "x", soon: true },
  { name: "WhatsApp", logo: "whatsapp", soon: true },
  { name: "Google Business", logo: "google", soon: true },
  { name: "Threads", logo: "threads", soon: true },
  { name: "TikTok", logo: "tiktok", soon: true },
  { name: "Snapchat", logo: "snapchat", soon: true },
  { name: "Pinterest", logo: "pinterest", soon: true },
  { name: "Reddit", logo: "reddit", soon: true },
  { name: "Messenger", logo: "messenger", soon: true },
  { name: "Twitch", logo: "twitch", soon: true },
  { name: "Tumblr", logo: "tumblr", soon: true },
  { name: "WeChat", logo: "wechat", soon: true },
];

/** "May 2025" from "2025-05". */
export function monthYear(date: string): string {
  const [y, m] = date.split("-").map(Number);
  return new Date(Date.UTC(y ?? 2000, (m ?? 1) - 1, 1)).toLocaleDateString("en-GB", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
}

/**
 * How it works, told as the landing film tells it (owner, 2026-12-20: "The homepage should also
 * be the same story. A bit more expanded. And interactive."): set it up once, decide how much it
 * does alone, check in each day, look at the numbers each week. `id` is the section's id on the
 * page (step-<id>), which the audio tour also uses.
 */
export type JourneyStep = { id: string; label: string; title: string; lead: string };

export const JOURNEY: JourneyStep[] = [
  {
    id: "setup",
    label: "Step one",
    title: "Set it up, once.",
    lead: "Give it your website and your Instagram page. Your AI team reads your site and fills in the answers. You just check them, pick your goals and connect your accounts.",
  },
  {
    id: "control",
    label: "Step two",
    title: "Decide how much it does on its own.",
    lead: "Start with suggestions only. Let it prepare the work and ask you first. Or let routine work run by itself, inside your rules and budgets.",
  },
  {
    id: "daily",
    label: "Step three",
    title: "Your daily check-in.",
    lead: "Your AI team plans, writes and checks the work. You open Home and see what's waiting. Read the post exactly as it will go out, and approve it with one click.",
  },
  {
    id: "weekly",
    label: "Every week",
    title: "Look at the numbers.",
    lead: "See what's growing, and what isn't. Every number comes straight from your own accounts, and shows how it was worked out.",
  },
];
