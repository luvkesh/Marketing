/**
 * The public landing page's name, copy and search-engine data. Everything here describes
 * what the app does today: no customer counts, ratings or results that were not measured.
 */

export const SITE_NAME = "Super Grow OS";

export const SITE_TITLE = "Super Grow OS: an AI marketing team for growing businesses";

export const SITE_DESCRIPTION =
  "No time for marketing, ad spend you can't explain, reports you don't trust? Super Grow OS " +
  "plans, writes, publishes, runs ads and measures results every day, inside the budget and " +
  "rules you set.";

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
export function siteUrl(env: Record<string, string | undefined> = process.env): string {
  const raw = (env.MOS_WEB_URL ?? "http://localhost:3000").trim().replace(/\/+$/, "");
  return /^https?:\/\/[a-z0-9.-]+(:\d{1,5})?$/i.test(raw) ? raw : "http://localhost:3000";
}

/** Paths search engines should not crawl: signed-in app, sign-in flow and admin. */
export const PRIVATE_PATHS = ["/o/", "/admin/", "/auth/", "/invitations/", "/integrations/", "/unsubscribe"];

export type Pain = { pain: string; fix: string };

/** Common marketing pains for owners and CMOs, and what the app does about each. */
export const PAINS: Pain[] = [
  {
    pain: "Marketing always slips to next week.",
    fix: "It plans your month and drafts every post, email and ad, so the work is ready when you are.",
  },
  {
    pain: "Ad money goes out and nobody can say where.",
    fix: "Spend can never pass the limits you set, and every change is recorded with who made it and why.",
  },
  {
    pain: "Reports look good but you can't trust them.",
    fix: "Numbers come straight from your own accounts, and each one shows its source. Missing data never shows as zero.",
  },
  {
    pain: "A full marketing team costs more than you can spend.",
    fix: "Specialist AI agents research, plan, write, publish and report, all in one app you control.",
  },
];

export type Feature = { title: string; body: string };

/** The five things the app does, shown as tiles. Short on purpose. */
export const FEATURES: Feature[] = [
  {
    title: "A plan that's always ready",
    body: "Market research, growth ideas and a month of content, each tied to a goal you set.",
  },
  {
    title: "Content in your voice",
    body: "Posts, emails, pages and ads written from one brief and checked against your brand rules.",
  },
  {
    title: "Everywhere your customers are",
    body: "Social, your website, email and WhatsApp, published on schedule.",
  },
  {
    title: "Ads that respect your budget",
    body: "Campaigns and budget changes proposed for you, with spend limits enforced in code.",
  },
  {
    title: "Results you can trust",
    body: "See what's working from your own data, with the source behind every number.",
  },
];

export type Guardrail = { title: string; body: string };

export const GUARDRAILS: Guardrail[] = [
  { title: "You approve what matters", body: "Choose what the AI may do alone and what it must ask you first." },
  { title: "Pause in one click", body: "One switch stops everything. Nothing goes out while it's paused." },
  { title: "Your keys stay yours", body: "You sign in on each platform's own page. The AI never sees your passwords." },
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
