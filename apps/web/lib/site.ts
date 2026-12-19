/**
 * The public landing page's name, copy and search-engine data. Everything here describes
 * what the app does today: no customer counts, ratings or results that were not measured.
 */

export const SITE_NAME = "Super Grow OS";

export const SITE_TITLE = "Super Grow OS: AI marketing team that works inside your rules";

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

export type Step = { title: string; body: string };

export const STEPS: Step[] = [
  {
    title: "Tell it about your business",
    body: "A four-step setup covers what you sell, your goals, your competitors and the accounts to connect. Each step saves as you go.",
  },
  {
    title: "Set goals, budgets and rules",
    body: "Pick what marketing should do this year, how much it may spend, what it must never say, and what needs your approval.",
  },
  {
    title: "AI plans and creates",
    body: "Agents research your market, find opportunities, draft a monthly plan and write posts, emails, pages and ads in your brand voice.",
  },
  {
    title: "You approve, it publishes and measures",
    body: "Approved work goes out on schedule. Results come back from your own accounts, with every number traced to its source.",
  },
];

export type Feature = { title: string; body: string };

export const FEATURES: Feature[] = [
  {
    title: "Market research and opportunities",
    body: "Reads your website, competitors, search queries and trends, then suggests where to grow and why, with the sources behind each idea.",
  },
  {
    title: "Strategy and content calendar",
    body: "Turns goals into a monthly plan. Every calendar entry serves a goal and is judged by a number you chose.",
  },
  {
    title: "Content studio",
    body: "Writes posts, captions, emails and web copy from one brief, adapts it to each channel, and checks it against your brand rules and approved claims.",
  },
  {
    title: "Social publishing",
    body: "Schedules and publishes approved posts to the accounts you connect. A post counts as published only when the platform confirms it.",
  },
  {
    title: "Website and SEO",
    body: "Finds pages to improve, drafts changes for review, and compares search results before and after each change.",
  },
  {
    title: "Email and WhatsApp",
    body: "Builds email campaigns and WhatsApp template broadcasts for the customer groups you choose, with unsubscribes honoured.",
  },
  {
    title: "Ads and budgets",
    body: "Proposes campaigns and budget changes. Spend limits are checked in code before anything reaches an ad platform.",
  },
  {
    title: "Community replies",
    body: "Drafts replies to comments and messages, and escalates anything sensitive to a person.",
  },
  {
    title: "Ask in plain words",
    body: "A built-in assistant answers questions about your marketing and takes you to the right page.",
  },
];

export type Guardrail = { title: string; body: string };

export const GUARDRAILS: Guardrail[] = [
  {
    title: "You decide how much it does alone",
    body: "Choose, per kind of action, whether the AI only suggests, asks first or acts on its own.",
  },
  {
    title: "Approvals with a second pair of eyes",
    body: "Whoever creates a piece of work can never be its final reviewer.",
  },
  {
    title: "Pause everything in one click",
    body: "Stop all AI activity, or just one channel, any time. Nothing goes out while it is paused.",
  },
  {
    title: "Budgets enforced in code",
    body: "Spend limits, permissions and policy checks are plain rules, never left to an AI's judgement.",
  },
  {
    title: "No passwords, ever",
    body: "You sign in on each platform's own page. The AI agents never hold credentials.",
  },
  {
    title: "A full activity history",
    body: "Every change is recorded with who made it and why, so you can always check what happened.",
  },
];

export type Faq = { question: string; answer: string };

export const FAQS: Faq[] = [
  {
    question: "What is Super Grow OS?",
    answer:
      "Super Grow OS is software that works like an AI marketing department. You set goals, budgets and rules, and AI agents research, plan, create content, publish, run ads and measure results within those limits.",
  },
  {
    question: "Will the AI post or spend money without asking me?",
    answer:
      "Only if you allow it. For each kind of action you choose whether the AI suggests, asks for approval or acts on its own, and budget limits are checked by code before any spend.",
  },
  {
    question: "Which channels does it work with?",
    answer:
      "It is built for social media, your website and search, email, WhatsApp and paid ads. You connect each account by signing in on the platform's own page, and you can disconnect at any time.",
  },
  {
    question: "How are results measured?",
    answer:
      "Numbers come from your connected accounts and are calculated in code from a fixed list of formulas. Each number shows where it came from, and missing data is shown as unavailable rather than zero.",
  },
  {
    question: "Is my business data kept separate?",
    answer:
      "Yes. Each company's data is isolated at the database level, and every action is written to an activity history you can review.",
  },
  {
    question: "Do I need a marketing team to use it?",
    answer:
      "No. It is designed so one owner or marketer can run it: a guided setup, plain-language screens and an assistant you can ask questions.",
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
