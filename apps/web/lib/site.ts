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

export type VideoPart = { start: number; title: string; text: string; say: string };

/**
 * The product video at the top of the page. The owner's words, in order (2026-12-19): the app
 * screenshot "should be replaced by a video that explain a lot more"; of the first, silent
 * cut: "too slow and has no audio. Add background music and commentary"; of the first voice:
 * "toooooo robotic. It needs to be warm and natural"; of the second: "the voice is good... But
 * add more expressions and excitement to it. It's marketing!"; of the picture: "a bit -
 * low-res"; once the app had its new look: "use the revised interface as per actual. We have
 * a better calendar interface!". Then, of the 36 second tour (2026-12-20): "The background
 * music is too kiddish. The video should be: 1. The problems faced by marketing teams 2. The
 * steps that users need to take to set up the account and on a day-to-day basis or even
 * weekly basis, how much control can they pass on to AI. 3. The result that they get. The
 * video right now is just panning still screens. There needs to be a lot more Motion
 * graphics and show mouse movements and clicks and actions being performed during the
 * video. The video should still be under 2mins".
 *
 * So this cut is a story in three acts, under two minutes: the problem, the steps (set up
 * once, choose how much the AI does alone, a daily check-in, a weekly look at the numbers)
 * and the result. Every app scene is a real action on the demo business Sunrise Holidays,
 * recorded from the app on the day in `recorded`: typing, ticking, a preview, a pause, an
 * approval, a post dragged to another day. The pointer and its clicks are drawn over those
 * recordings by the film's own layout, because a recording browser shows no pointer. Record
 * it again after any visible change to the screens it shows.
 *
 * A warm, lively voice talks over quiet music, and each part's short words are written on
 * the picture, so it also works with the sound off, which is how it starts. `mp4` is the
 * sharp file, `width` by `height`, for wide screens; `small` is a lighter copy for phones,
 * which is as sharp as a phone's screen; `webm` is for a browser that cannot play the other
 * two. For each part, `start` is the second it begins, `title` and `text` are its words as
 * shown under the video on a phone (the same words as on the picture, or shorter), and
 * `say` is what the voice says. `say` is the video's text for anyone who cannot watch or
 * hear it. The honesty rule applies here too: the words say only what the screens show, and
 * "the result" shows what the app reports on the demo business, never a customer's numbers.
 * The files are made by the scripts kept with the project's files (landing-video/source),
 * so change the words there and here together. Where the voice and the music come from is
 * written in public/landing/README.md.
 */
export const VIDEO_TOUR = {
  title: `How ${SITE_NAME} works`,
  mp4: "/landing/tour.mp4",
  small: "/landing/tour-small.mp4",
  webm: "/landing/tour.webm",
  poster: "/landing/tour-poster.webp",
  width: 1920,
  height: 1200,
  seconds: 110,
  recorded: "2026-12-20",
  parts: [
    // The problem.
    { start: 0, title: "Marketing never stops.", text: "Every day brings more to do.", say: "Marketing never stops." },
    {
      start: 2.5,
      title: "So much to do.",
      text: "A post to write. Comments to answer. Ads to watch. A website to keep fresh.",
      say: "A post to write. Comments to answer. Ads to watch. A website to keep fresh.",
    },
    {
      start: 7.5,
      title: "Every channel wants something.",
      text: "Every single day.",
      say: "Every channel wants something, every single day.",
    },
    {
      start: 11.25,
      title: "What actually worked?",
      text: "When the month ends, it is hard to say.",
      say: "And when the month ends, it's hard to say what actually worked.",
    },
    { start: 15, title: "There's a calmer way.", text: SITE_NAME, say: "There's a calmer way." },
    // Step one: set up.
    {
      start: 17.5,
      title: "Step one: set it up, once.",
      text: "A short, guided setup.",
      say: "Step one: set it up, once.",
    },
    {
      start: 20,
      title: "Tell it about your business.",
      text: "What you sell, who buys it and where.",
      say: "Tell it about your business.",
    },
    {
      start: 26.875,
      title: "Pick your goals, in plain words.",
      text: "Tick what marketing should do for you.",
      say: "Pick your goals, in plain words.",
    },
    {
      start: 31.875,
      title: "Connect the accounts you already use.",
      text: "It never asks for your passwords.",
      say: "And connect the accounts you already use. It never asks for your passwords.",
    },
    // Step two: how much the AI does alone.
    {
      start: 37.5,
      title: "Step two: your level of control.",
      text: "Decide how much it does on its own.",
      say: "Step two: decide how much it does on its own.",
    },
    {
      start: 40.625,
      title: "Start with suggestions only.",
      text: "Or let it prepare the work, and ask you first.",
      say: "Start with suggestions only. Let it prepare the work, and ask you first.",
    },
    {
      start: 45.25,
      title: "Or let routine work run by itself.",
      text: "Always inside your rules and budgets.",
      say: "Or let routine work run by itself, inside your rules and budgets.",
    },
    {
      start: 49.375,
      title: "See what changes before you save.",
      text: "A preview comes first, every time.",
      say: "You see exactly what changes, before anything is saved.",
    },
    {
      start: 56.25,
      title: "One button pauses everything.",
      text: "Nothing new goes out until you lift the pause.",
      say: "And one button pauses everything.",
    },
    // Step three: every day.
    {
      start: 60,
      title: "Step three: your daily check-in.",
      text: "Open Home and see what is waiting.",
      say: "Step three: your daily check-in.",
    },
    {
      start: 62.5,
      title: "Open Home. See what's waiting.",
      text: "Your AI team plans, writes and checks the work.",
      say: "Your AI team plans, writes and checks the work. You open Home, and see what's waiting.",
    },
    {
      start: 68.125,
      title: "Approve with one click.",
      text: "It goes ahead exactly as shown.",
      say: "Read it, and approve with one click.",
    },
    {
      start: 74.375,
      title: "Another day? Just drag it.",
      text: "The post keeps its time.",
      say: "Want a post on another day? Just drag it.",
    },
    // Step four: every week.
    {
      start: 80,
      title: "Every week: look at the numbers.",
      text: "Each number's trend, week by week.",
      say: "And once a week, look at the numbers.",
    },
    {
      start: 82.5,
      title: "Straight from your own accounts.",
      text: "Every number shows how it was worked out.",
      say: "They come straight from your own accounts, and every one shows how it was worked out.",
    },
    // The result.
    { start: 90, title: "The result?", text: "Here is what you get.", say: "The result?" },
    {
      start: 91.875,
      title: "A whole month, planned.",
      text: "Every post has a day and a channel.",
      say: "A whole month, planned.",
    },
    {
      start: 94.375,
      title: "Every post, checked before it goes out.",
      text: "Against your own rules.",
      say: "Every post, checked before it goes out.",
    },
    {
      start: 97.5,
      title: "Numbers you can trust.",
      text: "With how each one was worked out.",
      say: "Numbers you can trust.",
    },
    {
      start: 100,
      title: "A quiet Home that says: all clear.",
      text: "Nothing needs you right now.",
      say: "And a quiet Home, that says: all clear.",
    },
    {
      start: 103.75,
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
    say: "Welcome to Super Grow OS, your very own AI marketing team! You set a goal and a budget, and it runs your marketing for you, day and night. Let's take a quick tour.",
    audio: "/landing/tour/welcome.mp3",
  },
  {
    target: "pain-title",
    label: "The problem",
    say: "Let's be honest. Marketing is a full-time job. There's never time to post, ad money disappears, and the reports are hard to trust. Well, now you can hand all of it over!",
    audio: "/landing/tour/problem.mp3",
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
    target: "control-title",
    label: "Control",
    say: "And you? You stay in charge! You choose what needs your yes, one tap pauses everything, and it never asks for your passwords.",
    audio: "/landing/tour/control.mp3",
  },
  {
    target: "cta-title",
    label: "Get started",
    say: "That's Super Grow OS. A few short steps to set up, and then it just runs. So go on, press Start growing, and let's grow!",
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
