/**
 * The public landing page's name, copy and search-engine data. Everything here describes
 * what the app does today: no customer counts, ratings or results that were not measured.
 */

export const SITE_NAME = "Super Grow OS";

export const SITE_TITLE =
  "Super Grow OS: AI marketing that runs itself";

export const SITE_DESCRIPTION =
  "Set a goal and a budget. Super Grow OS plans, creates, publishes, advertises and improves " +
  "your marketing day and night, on its own, inside the limits you set.";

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
  "/pay/",
];

export type Pain = { pain: string; icon: string };

/** Common marketing pains for owners and CMOs. A few words each: people skim. */
export const PAINS: Pain[] = [
  { pain: "No time to post", icon: "hourglass" },
  { pain: "Ad money that vanishes", icon: "banknote-arrow-up" },
  { pain: "Reports nobody trusts", icon: "search" },
  { pain: "A team you can't afford", icon: "wallet" },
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
    title: "It plans your month.",
    body: "Studies your market, spots what's rising and fills your calendar. Every post serves a goal.",
    icon: "calendar",
    art: "plan",
    chips: ["Market research", "Fresh ideas", "Full calendar"],
  },
  {
    eyebrow: "Create",
    title: "It writes like you.",
    body: "Posts, emails, pages and ads in your brand's voice. Every claim checked before it goes out.",
    icon: "notebook-pen",
    art: "create",
    chips: ["Your voice", "Brand checks", "Approved claims"],
  },
  {
    eyebrow: "Publish",
    title: "It ships on time.",
    body: "Social, website, email and WhatsApp. Scheduled, sent and confirmed live by each platform.",
    icon: "rocket",
    art: "publish",
    chips: ["Social", "Website", "Email", "WhatsApp"],
  },
  {
    eyebrow: "Advertise",
    title: "It spends with discipline.",
    body: "Tunes your ads around the clock. Never spends past the limit you set.",
    icon: "megaphone",
    art: "ads",
    chips: ["Hard budget limits", "Always tuning", "Every change logged"],
  },
  {
    eyebrow: "Measure",
    title: "It shows the truth.",
    body: "Real numbers from your own accounts. Every figure shows where it came from.",
    icon: "trending-up",
    art: "results",
    chips: ["Your own data", "Source on every number", "No guesswork"],
  },
];

export type Guardrail = { title: string; icon: string };

export const GUARDRAILS: Guardrail[] = [
  { title: "You choose what needs your yes", icon: "shield-check" },
  { title: "One tap pauses everything", icon: "circle-pause" },
  { title: "Your passwords stay with you", icon: "key" },
];

export type Faq = { question: string; answer: string };

export const FAQS: Faq[] = [
  {
    question: "What is Super Grow OS?",
    answer:
      "An AI marketing team in one app. You set the goals, budgets and rules. It plans, creates, publishes, runs ads and measures results inside them.",
  },
  {
    question: "Will it post or spend without asking me?",
    answer:
      "Only where you say so. For each kind of action you choose: suggest, ask first, or act alone. Budget limits are enforced in code before any money moves.",
  },
  {
    question: "Where does it work?",
    answer:
      "Social media, your website and search, email, WhatsApp and paid ads. You connect each account on the platform's own sign-in page and can disconnect any time.",
  },
  {
    question: "Do I need a marketing team?",
    answer:
      "No. Guided setup, plain words on every screen and a built-in assistant let one person run it all.",
  },
];

export type TourStep = { target: string; label: string; say: string };

/**
 * The audio tour (owner, 2026-12-19): a spoken walk through the landing page, started only
 * when the visitor presses the button. `target` is the id of the part of the page each step
 * shows. The words follow the page's own copy, so the same honesty rule applies, and each
 * step is short because some browsers cut off long speech.
 */
export const TOUR: TourStep[] = [
  {
    target: "hero-title",
    label: "Welcome",
    say: "Welcome to Super Grow OS, your AI marketing team. You set a goal and a budget, and it runs your marketing day and night. Here is a short tour.",
  },
  {
    target: "pain-title",
    label: "The problem",
    say: "Marketing is a full-time job. There is no time to post, ad money vanishes, and reports are hard to trust. You can hand all of it over.",
  },
  {
    target: "feature-plan",
    label: "Plan",
    say: "First, it plans your month. It studies your market, spots what is rising, and fills your calendar, so every post serves a goal.",
  },
  {
    target: "feature-create",
    label: "Create",
    say: "Then it writes like you. Posts, emails, pages and ads in your brand's voice, with every claim checked before it goes out.",
  },
  {
    target: "feature-publish",
    label: "Publish",
    say: "It ships on time, to social media, your website, email and WhatsApp. Each platform confirms when a post is live.",
  },
  {
    target: "feature-ads",
    label: "Advertise",
    say: "It runs your ads with discipline. It tunes them around the clock, and it never spends past the limit you set.",
  },
  {
    target: "feature-results",
    label: "Measure",
    say: "And it shows the truth. Real numbers from your own accounts, and every figure shows where it came from.",
  },
  {
    target: "control-title",
    label: "Control",
    say: "You stay in charge. You choose what needs your yes, one tap pauses everything, and your passwords stay with you.",
  },
  {
    target: "cta-title",
    label: "Get started",
    say: "That is Super Grow OS. A few short steps to set up, and then it runs. Press Start growing when you are ready.",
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
