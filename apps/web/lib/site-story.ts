/**
 * The landing page told as a pitch (owner, 2026-12-20): the problem first, in detail, then the
 * matching fix. "The deeper the problem and the more the user connects to the problem, the more
 * interesting the solution."
 *
 * Honesty rules (tested in test/site-story.test.ts):
 * - The problem may name any channel a business deals with. The fix names only channels the
 *   app really publishes to, each tied to its connector folder in apps/api/src/mos/connectors.
 * - Figures and quotes come only from public research, each with its publisher, title, date
 *   and a link to where it was read. No made-up testimonials, no customer counts.
 */

export type StoryChannel = {
  name: string;
  /** A key of lib/channel-brands.ts for the official logo, or a 3D picture name. */
  logo?: string;
  icon?: string;
};

/** Where a business's customers are. Logos where a brand publishes one we may show. */
export const EVERYWHERE: StoryChannel[] = [
  { name: "Instagram", logo: "instagram" },
  { name: "Facebook", logo: "facebook" },
  // Simple Icons has no LinkedIn mark (LinkedIn asked for it to be taken out): a 3D picture.
  { name: "LinkedIn", icon: "handshake" },
  { name: "YouTube", logo: "youtube" },
  { name: "X", logo: "x" },
  { name: "Threads", logo: "threads" },
  { name: "Email", icon: "mail" },
  { name: "WhatsApp", logo: "whatsapp" },
  { name: "Text messages", icon: "messages-square" },
];

/** What each of those channels wants from you, every week. */
export const DEMANDS = [
  "its own size",
  "its own words",
  "its own best time",
  "its own replies",
  "its own reports",
];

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
    says: "59% of marketing chiefs say they don't have enough budget to carry out their strategy.",
    publisher: "Gartner",
    title: "2025 CMO Spend Survey",
    date: "2025-05",
    url: "https://www.gartner.com/en/newsroom/press-releases/2025-05-12-gartner-2025-cmo-spend-survey-reveals-marketing-budgets-have-flatlined-at-seven-percent-of-overall-company-revenue",
    sample: "402 CMOs and marketing leaders in North America, the UK and Europe",
    badge: { initials: "G", color: "#002856" },
  },
  {
    says: "“…marketing spending has stalled at a level that falls short for many CMOs.”",
    who: "Ewan McIntyre, VP Analyst, Gartner",
    publisher: "Gartner",
    title: "2025 CMO Spend Survey",
    date: "2025-05",
    url: "https://www.gartner.com/en/newsroom/press-releases/2025-05-12-gartner-2025-cmo-spend-survey-reveals-marketing-budgets-have-flatlined-at-seven-percent-of-overall-company-revenue",
    sample: "Quoted in Gartner's press release",
    badge: { initials: "EM", color: "#002856" },
  },
  {
    says: "For small businesses, the top frustrations: not knowing what's working (23%), marketing being too expensive to do well (21%) and too much time to manage (19%).",
    publisher: "Constant Contact, reported by MarketingProfs",
    title: "Small Business Now",
    date: "2025-06",
    url: "https://www.marketingprofs.com/charts/2025/53746/small-business-frustrations-with-marketing-study-constant-contact",
    sample: "2,500 small business decision-makers in the US, UK, Canada and Australia",
    badge: { initials: "CC", color: "#1856ED" },
  },
];

export type HubChannel = { name: string; logo?: string; icon?: string; connector: string };

/** The fix: the channels the app publishes to today, each with its connector folder. */
export const HUB: HubChannel[] = [
  { name: "Instagram", logo: "instagram", connector: "instagram" },
  { name: "Facebook", logo: "facebook", connector: "facebook_pages" },
  { name: "WhatsApp", logo: "whatsapp", connector: "whatsapp_cloud" },
  { name: "Email", icon: "mail", connector: "amazon_ses" },
  { name: "Your website", icon: "globe", connector: "pages.py" },
];

/** The matching problem shown above each feature chapter (keys are FEATURES[].art). */
export const PROBLEMS = {
  plan: "Every Monday starts with a blank calendar.",
  create: "Every channel wants different words, and there's only one of you.",
  publish: "Posting to each app by hand eats the whole day.",
  ads: "Ad money leaks while you sleep.",
  results: "Every platform grades its own homework.",
} as const;

/** "May 2025" from "2025-05". */
export function monthYear(date: string): string {
  const [y, m] = date.split("-").map(Number);
  return new Date(Date.UTC(y ?? 2000, (m ?? 1) - 1, 1)).toLocaleDateString("en-GB", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
}
