/**
 * The public landing page's name, copy and search-engine data. Everything here describes
 * what the app does today: no customer counts, ratings or results that were not measured.
 */

export const SITE_NAME = "Super Grow OS";

export const SITE_TITLE = "Super Grow OS: the AI marketing team that runs itself";

export const SITE_DESCRIPTION =
  "Super Grow OS is an AI marketing department for growing businesses. Set goals, budgets " +
  "and rules; AI agents research, plan, write, publish, run ads and report results, and you " +
  "approve what matters.";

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

export type Feature = { title: string; body: string };

/** The five things the app does, shown as tiles. Short on purpose. */
export const FEATURES: Feature[] = [
  {
    title: "Plans your month",
    body: "Research, opportunities and a content calendar built around your goals.",
  },
  {
    title: "Writes in your voice",
    body: "Posts, emails, pages and ads, checked against your brand rules.",
  },
  {
    title: "Publishes everywhere",
    body: "Social, website, email and WhatsApp, on schedule.",
  },
  {
    title: "Runs your ads",
    body: "Campaigns and budget changes, with spend limits enforced in code.",
  },
  {
    title: "Shows real results",
    body: "Every number comes from your own accounts and shows its source.",
  },
];

export type Guardrail = { title: string; body: string };

export const GUARDRAILS: Guardrail[] = [
  { title: "You approve", body: "Choose what the AI may do alone and what it must ask first." },
  { title: "Pause anytime", body: "One switch stops everything. Nothing goes out while paused." },
  { title: "No passwords", body: "You sign in on each platform. The AI never holds credentials." },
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
