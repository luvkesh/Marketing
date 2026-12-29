/**
 * The public landing page's name, copy and search-engine data. Everything here describes
 * what the app does today: no customer counts, ratings or results that were not measured.
 */

export const SITE_NAME = "AutoGrow X";

export const SITE_TITLE =
  "AutoGrow X: AI marketing that runs itself";

/**
 * The Open Graph fields every page shares. No title, description or url: Next fills og:title
 * and og:description from each page's own, so a shared /css-lib link does not preview as the
 * home page (t1-12). The landing page adds its url.
 */
export const SITE_OPEN_GRAPH = { type: "website", siteName: SITE_NAME, locale: "en_IN" } as const;

export const SITE_DESCRIPTION =
  "Set a goal and a budget. AutoGrow X plans, creates, publishes, advertises and improves " +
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
  "/book/",
  "/l/",
];

export type Pain = { pain: string; icon: string };

/** The daily work that never stops, as the landing film says it (2026-12-20). */
export const PAINS: Pain[] = [
  { pain: "A post to write", icon: "notebook-pen" },
  { pain: "Comments to answer", icon: "messages-square" },
  { pain: "Ads to watch", icon: "megaphone" },
  { pain: "A website to keep fresh", icon: "globe" },
];

export type Art = "plan" | "create" | "publish" | "ads" | "results";

/** `title` is the job's one line, in the owner's words (2026-12-20). */
export type Feature = { eyebrow: string; title: string; art: Art };

/** The five jobs, one chapter each, each with a working example of the app's own screen. */
export const FEATURES: Feature[] = [
  {
    eyebrow: "Plan",
    title: "Set your goals. Your AI team researches, finds opportunities and plans your month.",
    art: "plan",
  },
  {
    eyebrow: "Create",
    title: "It writes content, creates campaigns and adapts everything to your brand and each channel.",
    art: "create",
  },
  {
    eyebrow: "Publish",
    title: "Your content goes live on schedule, across your connected channels.",
    art: "publish",
  },
  {
    eyebrow: "Advertise",
    title: "Your AI team manages campaigns, monitors performance and works within your budget.",
    art: "ads",
  },
  {
    eyebrow: "Measure",
    title: "See what's working, where your money goes and what results you're getting.",
    art: "results",
  },
];

export type Guardrail = { title: string; icon: string };

export const GUARDRAILS: Guardrail[] = [
  { title: "Your budgets.", icon: "wallet" },
  { title: "Your rules.", icon: "shield-check" },
  { title: "Your decisions.", icon: "badge-check" },
  { title: "One tap pauses everything.", icon: "circle-pause" },
];

export type Faq = { question: string; answer: string };

export const FAQS: Faq[] = [
  {
    question: "What is AutoGrow X?",
    answer:
      "An AI marketing team in one app. You set the goals, budgets and rules. It plans, creates, publishes, runs ads and measures results inside them.",
  },
  {
    question: "Will it post or spend without asking me?",
    answer:
      "Only where you say so. For each kind of action you choose: suggest, ask first, or act alone. Spending limits are checked automatically before any money is spent, and nothing goes past them.",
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

export type VideoPart = { start: number; title: string; text: string; say: string };

/**
 * The product video at the top of the page. The owner (2026-12-29), of every film "including
 * homepage": "the videos are not that great. It should be a lot more interesting, professional,
 * and to the point. And also simple." So the two-minute story that stood here became a film of
 * under a minute that says one thing at a time, in a few large words, with one picture. The
 * earlier cuts and what the owner said of each are in the git history of
 * public/landing/README.md (up to 4ba73713a).
 *
 * A warm voice talks over quiet music, and its words arrive on the picture as they are said, so
 * it also works with the sound off, which is how it starts. `mp4` is the sharp file, `width` by
 * `height`, for wide screens; `small` is a lighter copy for phones; `webm` is for a browser that
 * cannot play the other two. For each part, `start` is the second it begins, `title` and `text`
 * are its words as shown under the video on a phone, and `say` is what the voice says. `say` is
 * the video's text for anyone who cannot watch or hear it. The honesty rule applies here too:
 * the words say only what the app does, and that a person says yes and sets the limits.
 * The film is made by the scripts kept with the project's files (public/landing/README.md says
 * where), so change the words there and here together.
 */
export const VIDEO_TOUR = {
  title: `How ${SITE_NAME} works`,
  mp4: "/landing/tour.mp4",
  small: "/landing/tour-small.mp4",
  webm: "/landing/tour.webm",
  poster: "/landing/tour-poster.webp",
  width: 1920,
  height: 1080,
  seconds: 90,
  recorded: "2026-12-29",
  // The owner (2026-12-29), of every film "including homepage": "It should be a lot more interesting,
  // professional, and to the point. And also simple." So one thing at a time, in the fewest words.
  // And of the first, 50-second cut: "too short, but good for the part that it covers".
  parts: [
    {
      start: 0,
      title: "Marketing never stops.",
      text: "Posts, comments, prices, ads: all at once.",
      say: "Marketing never stops.",
    },
    {
      start: 4.2,
      title: "Now, you can.",
      text: "Your AI team does the daily work.",
      say: "Now, you can.",
    },
    {
      start: 6.6,
      title: `This is ${SITE_NAME}.`,
      text: "Your AI marketing team.",
      say: `This is ${SITE_NAME}. Your AI marketing team.`,
    },
    {
      start: 11.4,
      title: "An army of experts.",
      text: "A strategist, a copywriter, a data analyst and many more.",
      say: "You get an army of experts. A strategist. A copywriter. A data analyst. And many more.",
    },
    {
      start: 21,
      title: "It learns your business.",
      text: "Just give it your website.",
      say: "Give it your website, and it learns your business.",
    },
    {
      start: 25.8,
      title: "It plans your month.",
      text: "Every channel on one calendar.",
      say: "It plans your month.",
    },
    {
      start: 29.4,
      title: "It writes every post.",
      text: "And makes the pictures and the videos.",
      say: "Writes every post. Makes the pictures. Even the videos.",
    },
    {
      start: 35.4,
      title: "In your customers' language.",
      text: "In English, in Hindi and in more Indian languages.",
      say: "In English. In Hindi. In the language your customers speak.",
    },
    {
      start: 40.2,
      title: "You just say yes.",
      text: "You read it first, then approve it.",
      say: "You just say yes.",
    },
    {
      start: 43.8,
      title: "Then it goes to work.",
      text: "Posting, replying and running your ads.",
      say: "Then it goes to work. Posting. Replying. Running your ads. Day and night.",
    },
    {
      start: 51,
      title: "It spots ready buyers.",
      text: "And lines them up for you.",
      say: "It spots the people who are ready to buy, and lines them up for you.",
    },
    {
      start: 55.8,
      title: "It keeps watch for you.",
      text: "Your competitors, your reviews and the next festival.",
      say: "It watches your competitors. It reads your reviews. It never misses a festival. And that is just the start.",
    },
    {
      start: 65.4,
      title: "Always inside your limits.",
      text: "You set them, and you can change them.",
      say: "Always inside the limits you set. And you choose the budget.",
    },
    {
      start: 70.2,
      title: "It shows you what's working.",
      text: "Your numbers, in plain words.",
      say: "And it shows you what's working.",
    },
    {
      start: 73.8,
      title: "If a number drops,",
      text: "it shows you where, and what to do next.",
      say: "And if a number drops, it shows you where, and what to do next.",
    },
    {
      start: 78.6,
      title: "Your business, every morning.",
      text: "All of it on one page.",
      say: "Every morning, your whole business, on one page.",
    },
    {
      start: 83.4,
      title: "Marketing that runs itself.",
      text: `That's ${SITE_NAME}.`,
      say: `${SITE_NAME}. Marketing that runs itself.`,
    },
  ],
} as const;

/** The part of the video that is on screen at `seconds`. */
export function videoPartAt(seconds: number): VideoPart | undefined {
  return [...VIDEO_TOUR.parts].reverse().find((part) => seconds >= part.start);
}

export type TourStep = { target: string; label: string; say: string; audio: string };

/**
 * The audio tour (owner, 2026-12-19): a spoken walk through the landing page, started only
 * when the visitor presses the button. `target` is the id of the part of the page each step
 * shows. The words follow the page's own copy, so the same honesty rule applies. `audio` is
 * the recording of `say` in public/ (one warm recorded voice for every visitor, owner
 * 2026-12-19: the browser's own voices sounded robotic). Changing `say` means recording that
 * part again: public/landing/tour/words.json holds the words each file was recorded from, and
 * test/site.test.ts fails when the two differ.
 */
export const TOUR: TourStep[] = [
  {
    target: "hero-title",
    label: "Welcome",
    say: "Welcome to AutoGrow X, your entire marketing department, on autopilot! You set the goals and the budgets, and your AI team takes care of everything else.",
    audio: "/landing/tour/welcome.mp3",
  },
  {
    target: "pain-title",
    label: "The problem",
    say: "Marketing never stops. Your customers are on every channel, and each one wants something different, every single day. And when the month ends, it's hard to say what actually worked.",
    audio: "/landing/tour/never-stops.mp3",
  },
  {
    target: "proof-title",
    label: "The research",
    say: "And it's not just you. Even big marketing teams can't keep up! Research from Adobe and Gartner says demand for content keeps growing, while budgets fall short.",
    audio: "/landing/tour/research.mp3",
  },
  {
    target: "hub-title",
    label: "A calmer way",
    say: "There's a calmer way. Meet AutoGrow X: an AI marketing team that does the daily work for you.",
    audio: "/landing/tour/fix.mp3",
  },
  {
    target: "team-title",
    label: "AI team",
    say: "And you get an army of experts, each a master of its craft. Your copywriter writes in your voice. Your social writer shapes each post. Your analyst explains your numbers.",
    audio: "/landing/tour/team.mp3",
  },
  {
    target: "step-setup-title",
    label: "Step one",
    say: "Step one: set it up, once. Give it your website and your Instagram page. Your AI team reads your site, and fills in the answers. You just check the answers, and fix anything that's off.",
    audio: "/landing/tour/setup.mp3",
  },
  {
    target: "step-control-title",
    label: "Step two",
    say: "Step two: decide how much it does on its own. Start with suggestions only. Let it prepare the work, and ask you first. Or let routine work run by itself, inside your rules and budgets.",
    audio: "/landing/tour/control.mp3",
  },
  {
    target: "step-daily-title",
    label: "Step three",
    say: "Step three: your daily check-in. Your AI team plans, writes and checks the work. You open Home, and see what's waiting. Read the post, exactly as it will go out. Then approve it with one click.",
    audio: "/landing/tour/daily.mp3",
  },
  {
    target: "step-weekly-title",
    label: "Every week",
    say: "And once a week, look at the numbers. See what's growing, and what isn't. They come straight from your own accounts, and every single one shows how it was worked out.",
    audio: "/landing/tour/weekly.mp3",
  },
  {
    target: "result-title",
    label: "What you get",
    say: "So, what do you get? A whole month of posts, planned and ready. Every post checked, before it ever goes out. And a quiet Home screen that says: all clear.",
    audio: "/landing/tour/result.mp3",
  },
  {
    target: "more-title",
    label: "And many more",
    say: "And many more. Pictures, short videos, ads: all handled. You get the idea!",
    audio: "/landing/tour/more.mp3",
  },
  {
    target: "versus-title",
    label: "Old way",
    say: "The old way is over. No more juggling agencies, freelancers and endless logins. Just one connected AI team, working around the clock, with you always in control.",
    audio: "/landing/tour/versus.mp3",
  },
  {
    target: "cta-title",
    label: "Get started",
    say: "That's AutoGrow X! You build your business, and we'll take care of the marketing. So go on, press Get started, and let's grow!",
    audio: "/landing/tour/start.mp3",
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
        image: `${origin}${VIDEO_TOUR.poster}`,
        featureList: FEATURES.map((f) => f.title),
        publisher: { "@id": `${origin}/#organization` },
      },
      {
        "@type": "VideoObject",
        "@id": `${origin}/#tour-video`,
        name: VIDEO_TOUR.title,
        description: VIDEO_TOUR.parts.map((part) => `${part.title} ${part.text}`).join(" "),
        transcript: VIDEO_TOUR.parts.map((part) => part.say).join(" "),
        thumbnailUrl: [`${origin}${VIDEO_TOUR.poster}`],
        contentUrl: `${origin}${VIDEO_TOUR.mp4}`,
        uploadDate: `${VIDEO_TOUR.recorded}T00:00:00+05:30`,
        duration: `PT${VIDEO_TOUR.seconds}S`,
        inLanguage: "en-IN",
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
