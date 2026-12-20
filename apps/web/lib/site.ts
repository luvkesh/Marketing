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
];

export type Pain = { pain: string; icon: string };

/** What a full-time marketer does every day (the owner's words, 2026-12-20). */
export const PAINS: Pain[] = [
  { pain: "Post at the right time", icon: "alarm-clock" },
  { pain: "Keep an eye on advertising money", icon: "banknote-arrow-up" },
  { pain: "Stay ahead of festivals, trends and launches", icon: "party-popper" },
  { pain: "Respond to customers", icon: "messages-square" },
  { pain: "Track performance and prepare reports", icon: "chart-column" },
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

export type VideoPart = { start: number; title: string; text: string; say: string };

/**
 * The product tour video at the top of the page (owner, 2026-12-19: the app screenshot
 * "should be replaced by a video that explain a lot more"; of the first, silent cut: "too
 * slow and has no audio. Add background music and commentary"; of the first voice: "toooooo
 * robotic. It needs to be warm and natural"; of the second: "the voice is good... But add
 * more expressions and excitement to it. It's marketing!"; of the picture: "a bit -
 * low-res"; and once the app had its new look: "use the revised interface as per actual. We
 * have a better calendar interface!"). It was recorded from the app itself on the demo
 * business Sunrise Holidays, the last time on the day in `recorded`: record the picture
 * again after any visible change to the screens it shows. A
 * warm, lively voice talks over quiet music, and each part's short words are written on the
 * picture, so it also works with the sound off, which is how it starts. `mp4` is the sharp
 * file, `width` by `height`, for wide screens; `small` is a lighter copy for phones, which
 * is as sharp as a phone's screen; `webm` is for a browser that cannot play the other two.
 * For each part, `start` is the second it begins, `title` and `text` are the words on the
 * picture, and `say` is what the voice says: the same thing, worded the way a person
 * talks. `say` is the video's text for anyone who cannot watch or hear it. The honesty rule
 * applies here too: the words say only what the screens show. The files are made by the
 * scripts kept with the project's files (landing-video/source), so change the words there
 * and here together. Where the voice and the music come from is written in
 * public/landing/README.md.
 */
export const VIDEO_TOUR = {
  title: "A quick look inside Super Grow OS",
  mp4: "/landing/tour.mp4",
  small: "/landing/tour-small.mp4",
  webm: "/landing/tour.webm",
  poster: "/landing/tour-poster.webp",
  width: 1920,
  height: 1200,
  seconds: 36,
  recorded: "2026-12-20",
  parts: [
    {
      start: 0,
      title: `Meet ${SITE_NAME}.`,
      text: "Your AI marketing team.",
      say: `Meet ${SITE_NAME}, your AI marketing team!`,
    },
    {
      start: 4,
      title: "Tell it what you want.",
      text: "Pick your goals in plain words.",
      say: "Just tell it what you want! Then pick your goals, in plain words.",
    },
    {
      start: 8,
      title: "One calm home.",
      text: "See what needs you, at a glance.",
      say: "You get one calm home, where you see what needs you at a glance.",
    },
    {
      start: 12,
      title: "Your month, planned.",
      text: "Every post has a day, a channel and a goal.",
      say: "Your whole month, planned for you! Every post has a day, a channel, and a goal.",
    },
    {
      start: 16.5,
      title: "Nothing goes out unchecked.",
      text: "Every piece is checked against your rules.",
      say: "And nothing goes out unchecked! Every piece is checked against your own rules first.",
    },
    {
      start: 21.5,
      title: "Numbers you can trust.",
      text: "Straight from your own accounts.",
      say: "The numbers? Ones you can trust, straight from your own accounts!",
    },
    {
      start: 25.5,
      title: "You stay in charge.",
      text: "Set how much the AI does alone, and pause it any time.",
      say: "And you always stay in charge! Decide how much the AI does on its own, and pause it whenever you like.",
    },
    {
      start: 32,
      title: "Marketing that runs itself.",
      text: SITE_NAME,
      say: `${SITE_NAME}. Marketing that runs itself!`,
    },
  ] satisfies VideoPart[],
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
    say: "Welcome to Super Grow OS, your entire marketing department, on autopilot! You set the goals and the budgets, and your AI team takes care of everything else.",
    audio: "/landing/tour/welcome.mp3",
  },
  {
    target: "everywhere-title",
    label: "Everywhere",
    say: "Here's the thing. Your customers are everywhere: Instagram, Facebook, YouTube, LinkedIn, Google, WhatsApp and your website. And every channel wants different content and attention!",
    audio: "/landing/tour/everywhere.mp3",
  },
  {
    target: "proof-title",
    label: "The research",
    say: "And it's not just you. Even big marketing teams can't keep up! Research from Adobe and Gartner says demand for content keeps growing, while budgets fall short.",
    audio: "/landing/tour/research.mp3",
  },
  {
    target: "pain-title",
    label: "The problem",
    say: "Let's be honest. Marketing is a full-time job. Posting on time, watching ad money, festivals, replies to customers and reports. And it never stops!",
    audio: "/landing/tour/problem.mp3",
  },
  {
    target: "hub-title",
    label: "The fix",
    say: "So meet Super Grow OS! Your entire marketing department, working as one. One goal, one budget, and one AI team that plans, creates, publishes, advertises and measures.",
    audio: "/landing/tour/fix.mp3",
  },
  {
    target: "team-title",
    label: "AI team",
    say: "Don't hire a marketing team. Switch one on! A strategist, researchers, writers, a brand guardian, a data analyst and more. Each has a job, and they work together around the clock.",
    audio: "/landing/tour/team.mp3",
  },
  {
    target: "feature-plan",
    label: "Plan",
    say: "First, it plans your whole month! It studies your market, spots what's rising, and fills your calendar, so every single post serves a goal.",
    audio: "/landing/tour/plan.mp3",
  },
  {
    target: "feature-create",
    label: "Create",
    say: "Then, it writes just like you! Posts, emails, pages and ads, all in your brand's voice. And every claim is checked before it goes out.",
    audio: "/landing/tour/create.mp3",
  },
  {
    target: "feature-publish",
    label: "Publish",
    say: "It publishes right on time, to social media, your website, email and WhatsApp. And each platform confirms the moment a post is live!",
    audio: "/landing/tour/publish.mp3",
  },
  {
    target: "feature-ads",
    label: "Advertise",
    say: "It runs your ads with real discipline. It tunes them around the clock, and it never, ever spends past the limit you set!",
    audio: "/landing/tour/advertise.mp3",
  },
  {
    target: "feature-results",
    label: "Measure",
    say: "And the numbers? Ones you can trust! Real figures, straight from your own accounts, and each one shows exactly where it came from.",
    audio: "/landing/tour/measure.mp3",
  },
  {
    target: "more-title",
    label: "More",
    say: "And that's just scratching the surface! There are dozens more tools inside, from search and competitor watch to reviews, leads, customer conversations and trends.",
    audio: "/landing/tour/more.mp3",
  },
  {
    target: "versus-title",
    label: "Old way",
    say: "The old way is over. No more juggling agencies, freelancers and endless logins. Just one connected AI team, working around the clock, with you always in control.",
    audio: "/landing/tour/versus.mp3",
  },
  {
    target: "control-title",
    label: "Control",
    say: "And you? You're always the boss! Choose what the AI does on its own, what needs your approval, and what never happens without you. One tap pauses everything.",
    audio: "/landing/tour/control.mp3",
  },
  {
    target: "start-title",
    label: "Getting started",
    say: "Getting started is simple! Connect your website, set your goals and budgets, and switch on your AI team. It reads your site and fills in the setup for you.",
    audio: "/landing/tour/steps.mp3",
  },
  {
    target: "cta-title",
    label: "Get started",
    say: "That's Super Grow OS. You build your business, and we'll take care of the marketing. So go on, press Get started, and let's grow!",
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
