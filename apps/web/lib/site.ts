/**
 * The public landing page's name, copy and search-engine data. Everything here describes
 * what the app does today: no customer counts, ratings or results that were not measured.
 */

export const SITE_NAME = "Super Grow OS";

export const SITE_TITLE =
  "Super Grow OS: autonomous AI marketing, on autopilot";

export const SITE_DESCRIPTION =
  "Give it a goal and a budget. Super Grow OS researches, plans, creates, publishes, runs " +
  "your ads and optimizes around the clock, on its own, inside the rules you set.";

export const SITE_KEYWORDS = [
  "AI marketing software",
  "AI marketing platform",
  "marketing automation",
  "AI marketing agents",
  "autonomous marketing",
  "AI content calendar",
  "social media automation",
  "SEO automation",
  "WhatsApp marketing",
  "email marketing automation",
  "ad budget management",
  "marketing analytics",
  "small business marketing",
  "marketing software India",
];

/** The site's public origin, from the deploy setting, without a trailing slash. */
export function siteUrl(
  env: Record<string, string | undefined> = process.env,
): string {
  const raw = (env.MOS_WEB_URL ?? "http://localhost:3000")
    .trim()
    .replace(/\/+$/, "");
  return /^https?:\/\/[a-z0-9.-]+(:\d{1,5})?$/i.test(raw)
    ? raw
    : "http://localhost:3000";
}

/** Paths search engines should not crawl: signed-in app, sign-in flow and admin. */
export const PRIVATE_PATHS = [
  "/o/",
  "/admin/",
  "/auth/",
  "/invitations/",
  "/integrations/",
  "/unsubscribe",
];

export type Pain = { pain: string; icon: string };

/** Common marketing pains for owners and CMOs. A few words each: people skim. */
export const PAINS: Pain[] = [
  { pain: "Marketing keeps slipping", icon: "hourglass-not-done" },
  { pain: "Ad spend you can't track", icon: "money-with-wings" },
  { pain: "Reports you can't trust", icon: "magnifying-glass-tilted-left" },
  { pain: "A team you can't afford", icon: "money-bag" },
];

export type Art = "plan" | "create" | "publish" | "ads" | "results";

export type Feature = {
  eyebrow: string;
  title: string;
  body: string;
  icon: string;
  art: Art;
  chips: string[];
};

/** The five things the app does, one panel each, image and words alternating sides. */
export const FEATURES: Feature[] = [
  {
    eyebrow: "Plan",
    title: "Your month, planned before Monday.",
    body: "Research, ideas and a full content calendar, each tied to your goals.",
    icon: "spiral-calendar",
    art: "plan",
    chips: ["Market research", "Growth ideas", "Content calendar"],
  },
  {
    eyebrow: "Create",
    title: "Content that sounds like you.",
    body: "Posts, emails, pages and ads from one brief, checked against your brand rules.",
    icon: "memo",
    art: "create",
    chips: ["Your brand voice", "Brand checks", "Approved claims"],
  },
  {
    eyebrow: "Publish",
    title: "Everywhere. On time.",
    body: "Social, website, email and WhatsApp, published on schedule and confirmed by each platform.",
    icon: "rocket",
    art: "publish",
    chips: ["Social", "Website", "Email", "WhatsApp"],
  },
  {
    eyebrow: "Advertise",
    title: "Ad spend on a leash.",
    body: "Campaigns tuned around the clock. Spend never passes the limit you set.",
    icon: "megaphone",
    art: "ads",
    chips: ["Budget limits", "Auto-optimise", "Every change logged"],
  },
  {
    eyebrow: "Measure",
    title: "Numbers you can trust.",
    body: "Results from your own accounts, with the source behind every number.",
    icon: "chart-increasing",
    art: "results",
    chips: ["Your own data", "Source on every number", "No guesses"],
  },
];

export type Guardrail = { title: string; icon: string };

export const GUARDRAILS: Guardrail[] = [
  { title: "You set what needs approval", icon: "shield" },
  { title: "Pause everything in one tap", icon: "pause-button" },
  { title: "Your passwords stay yours", icon: "key" },
];

export type Faq = { question: string; answer: string };

export const FAQS: Faq[] = [
  {
    question: "What is Super Grow OS?",
    answer:
      "Software that works like an AI marketing department. You set goals, budgets and rules, and AI agents plan, create, publish, run ads and measure results within those limits.",
  },
  {
    question: "Will it post or spend money without asking me?",
    answer:
      "Only if you allow it. For each kind of action you choose whether the AI suggests, asks for approval or acts on its own, and budget limits are checked in code before any spend.",
  },
  {
    question: "Which channels does it work with?",
    answer:
      "Social media, your website and search, email, WhatsApp and paid ads. You connect each account on the platform's own sign-in page and can disconnect any time.",
  },
  {
    question: "Do I need a marketing team?",
    answer:
      "No. A guided setup, plain-language screens and a built-in assistant let one owner or marketer run it.",
  },
];

/** Structured data for search engines: the organisation, the software and the FAQ. */
export function structuredData(origin: string): Record<string, unknown> {
  return {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "Organization",
        "@id": `${origin}/#organization`,
        name: SITE_NAME,
        url: `${origin}/`,
        logo: `${origin}/icon.svg`,
      },
      {
        "@type": "WebSite",
        "@id": `${origin}/#website`,
        name: SITE_NAME,
        url: `${origin}/`,
        publisher: { "@id": `${origin}/#organization` },
        inLanguage: "en-IN",
      },
      {
        "@type": "SoftwareApplication",
        "@id": `${origin}/#software`,
        name: SITE_NAME,
        applicationCategory: "BusinessApplication",
        applicationSubCategory: "Marketing automation",
        operatingSystem: "Web",
        url: `${origin}/`,
        description: SITE_DESCRIPTION,
        image: `${origin}/landing/setup-goals.webp`,
        featureList: FEATURES.map((f) => f.title),
        publisher: { "@id": `${origin}/#organization` },
      },
      {
        "@type": "FAQPage",
        "@id": `${origin}/#faq`,
        mainEntity: FAQS.map((f) => ({
          "@type": "Question",
          name: f.question,
          acceptedAnswer: { "@type": "Answer", text: f.answer },
        })),
      },
    ],
  };
}

/** JSON for a `<script type="application/ld+json">`, safe to place inside HTML. */
export function jsonLd(data: unknown): string {
  return JSON.stringify(data).replace(/</g, "\\u003c");
}
