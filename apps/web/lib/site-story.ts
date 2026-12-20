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
 * `where` proves the app reaches the channel: a file under apps/api/src/mos and a word that
 * file must hold (test/site-story.test.ts reads it). A channel the app does not reach yet has
 * `soon` instead, and the page marks it "Soon".
 */
export type HubChannel = {
  name: string;
  logo?: string;
  icon?: string;
  where?: { file: string; has: string };
  soon?: true;
};

/** The fix: AutoGrow X in the middle, every channel branching out (owner, 2026-12-20). */
export const HUB: HubChannel[] = [
  { name: "YouTube", logo: "youtube", where: { file: "publishing/capabilities.py", has: '"youtube"' } },
  { name: "Instagram", logo: "instagram", where: { file: "connectors/instagram/__init__.py", has: "" } },
  { name: "LinkedIn", logo: "linkedin", where: { file: "publishing/capabilities.py", has: '"linkedin"' } },
  { name: "Website", icon: "globe", where: { file: "connectors/pages.py", has: "" } },
  { name: "Facebook", logo: "facebook", where: { file: "connectors/facebook_pages/__init__.py", has: "" } },
  { name: "WhatsApp", logo: "whatsapp", where: { file: "connectors/whatsapp_cloud/__init__.py", has: "" } },
  { name: "X", logo: "x", where: { file: "publishing/capabilities.py", has: '"x"' } },
  { name: "Discord", logo: "discord", where: { file: "connectors/simulated/community_posting.py", has: "simulated_discord" } },
  { name: "Google Business", logo: "google", where: { file: "connectors/simulated/listing.py", has: "Google Business Profile" } },
  // The rest of the owner's list (2026-12-20): every platform, each marked "Soon" until a
  // connector reaches it. A name with no logo in lib/channel-brands.ts shows its initial.
  { name: "Threads", logo: "threads", soon: true },
  { name: "TikTok", logo: "tiktok", soon: true },
  { name: "Snapchat", logo: "snapchat", soon: true },
  { name: "Pinterest", logo: "pinterest", soon: true },
  { name: "Reddit", logo: "reddit", soon: true },
  { name: "Quora", logo: "quora", soon: true },
  { name: "Messenger", logo: "messenger", soon: true },
  { name: "Telegram", logo: "telegram", soon: true },
  { name: "Signal", logo: "signal", soon: true },
  { name: "Viber", logo: "viber", soon: true },
  { name: "LINE", logo: "line", soon: true },
  { name: "Twitch", logo: "twitch", soon: true },
  { name: "Tumblr", logo: "tumblr", soon: true },
  { name: "Bluesky", logo: "bluesky", soon: true },
  { name: "Mastodon", logo: "mastodon", soon: true },
  { name: "Picsart", logo: "picsart", soon: true },
  { name: "Josh", soon: true },
  { name: "Likee", soon: true },
  { name: "WeChat", logo: "wechat", soon: true },
  { name: "Weibo", logo: "weibo", soon: true },
  { name: "Douyin", logo: "douyin", soon: true },
  { name: "Kuaishou", logo: "kuaishou", soon: true },
  { name: "Xiaohongshu", logo: "xiaohongshu", soon: true },
  { name: "QQ", logo: "qq", soon: true },
  { name: "Qzone", logo: "qzone", soon: true },
  { name: "Tieba", soon: true },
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
