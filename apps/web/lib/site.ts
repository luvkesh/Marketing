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
 * Of the first story cut the owner said (2026-12-20): "It does not say 'Super Grow OS' after
 * there's a calmer way", "There are a few gaps in the audio commentary during the video.
 * There should not be any such gaps. The audio should have fewer gaps with the AI describing
 * a few more things" and "This still looks like an early V1". So the voice now names the
 * product right after "There's a calmer way", talks through every scene with no silence
 * longer than a second, and the picture was redesigned (headline over a floating app window,
 * designed transitions, sound design). Keep `say` full when a part changes: a part whose
 * line is much shorter than the part leaves a gap again.
 *
 * Of the second cut (2026-12-20): "Looks better. 1. Update the visuals as per newly built
 * interfaces. 2. But also show the profiles of all the newly created agents. Stating that
 * you get the power of all agents - each one solving a problem". So every app scene was
 * recorded again from the newest app (setup that starts with the website and fills in the
 * answers, the key numbers on Results), and a new scene right after the name shows a
 * profile card for every agent in TEAM (lib/site-showcase.ts) with the one job it does.
 * The film's cards are drawn from that list by hand: when TEAM or a hero picture changes,
 * draw that scene again. The words name no count of agents, so they stay true if it grows.
 *
 * Fifth cut (owner, 2026-12-20, twelve notes on the fourth): the channel logos are the app's
 * own tiles (ChannelLogo `tile`), "and many more" is spoken sentence by sentence with room
 * between, and the daily check-in says when it is needed: "this is required at the beginning
 * or if user keeps control with them. Not in level 5." So that part says it is for the start,
 * or while you keep control, and that the top level acts on its own, within your limits (the
 * app's own name for that level; what always needs a person still does).
 *
 * Sixth cut (owner, 2026-12-20: "You get the idea voiceover is still not having the effect.
 * It's like an excited rhetorical question" and "Later parts of the video are still not
 * replaced with the newer screens"): the line ends "You get the idea, right?", with the voice
 * going up on "right?"; every app screen is recorded again from the app as it is now, with the
 * level tiles on AI permissions, the new calendar, quality checks with an icon each, and on
 * Results a number that fell going straight to its "Fix a drop" screen.
 *
 * Seventh cut (owner, 2026-12-20: "Add an option to create multi lingual and multi currency
 * content and regional Indian conent and promote in specific geographic locations. On the main
 * app and also add in the presentation style and video."): a scene in the setup step adds a
 * market on the app's "Languages and markets" page (a state of India, its language, rupees).
 * Its words promise only what the app does now: a version of a post for that market, checked
 * and approved by a person, and ads aimed at states and cities. The app's "Draft with AI" for
 * those versions was switched on (PR 485) after this scene was filmed, so the film neither shows
 * nor promises it; a later cut can film it. To stay under two minutes, the levels
 * line is one sentence and the result goes straight to the month plan.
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
  seconds: 119.375,
  recorded: "2026-12-21",
  parts: [
    // The problem.
    {
      start: 0,
      title: "Marketing never stops.",
      text: "Every day brings more to do.",
      say: "Marketing never stops.",
    },
    {
      start: 1.875,
      title: "So much to do.",
      text: "A post to write. Comments to answer. Ads to watch. A website to keep fresh.",
      say: "A post to write. Comments to answer. Ads to watch. A website to keep fresh.",
    },
    {
      start: 6.875,
      title: "Every channel wants something.",
      text: "Every single day.",
      say: "Every channel wants something, every single day.",
    },
    {
      start: 10,
      title: "What actually worked?",
      text: "When the month ends, it is hard to say.",
      say: "And when the month ends, it's hard to say what actually worked.",
    },
    {
      start: 13.75,
      title: "There's a calmer way.",
      text: `Meet ${SITE_NAME}: an AI marketing team that does the daily work for you.`,
      say: `There's a calmer way. Meet ${SITE_NAME}: an AI marketing team that does the daily work for you.`,
    },
    // The AI team. The owner (2026-12-20) found "each one solving one problem" made the agents sound small,
    // and asked for an army of experts, three of them shown together, then all the others. The three named
    // are agents the app has (TEAM); pictures, short videos and ads are work the team does, not agents' names.
    {
      start: 20,
      title: "An army of experts.",
      text: "Each one a master of its craft.",
      say: "And you get an army of experts, each a master of its craft.",
    },
    {
      start: 23.75,
      title: "Meet a few of them.",
      text: "A copywriter, a social writer and a data analyst.",
      say: "Your copywriter writes in your voice. Your social writer shapes each post. Your analyst explains your numbers.",
    },
    {
      start: 30.625,
      title: "And many more.",
      text: "Pictures, short videos and ads, all handled for you.",
      say: "And there are many more. Pictures, short videos, ads: all handled for you. You get the idea, right?",
    },
    // Step one: set up.
    {
      start: 37.5,
      title: "Step one: set it up, once.",
      text: "A short, guided setup.",
      say: "Step one: set it up, once.",
    },
    {
      start: 40,
      title: "Give it your website.",
      text: "It reads your site and fills in the answers. Add your Instagram page too.",
      say: "Give it your website and your Instagram page. Your AI team reads your site, and fills in the answers.",
    },
    {
      start: 46.25,
      title: "You just check the answers.",
      text: "Filled in from your website. Fix anything that's off.",
      say: "You just check the answers, and fix anything that's off.",
    },
    {
      start: 50,
      title: "Pick your goals, in plain words.",
      text: "Some are suggested for you. Just tap.",
      say: "Then pick your goals, in plain words. Just tap them.",
    },
    // Markets (owner, 2026-12-20): languages, currencies and places in India.
    {
      start: 53.75,
      title: "Selling in more places? Add a market.",
      text: "Each post can have its own version, checked and approved by a person. Ads can aim at states and cities.",
      say: "Selling in more places? Add a market, with its own language and currency.",
    },
    {
      start: 58.75,
      title: "Connect the accounts you already use.",
      text: "You sign in on their own pages. It never sees a password.",
      say: "Last, connect your accounts. It never sees a password.",
    },
    // Step two: how much the AI does alone.
    {
      start: 62.5,
      title: "Step two: your level of control.",
      text: "Decide how much it does on its own.",
      say: "Step two: decide how much it does on its own.",
    },
    {
      start: 65.625,
      title: "Start with suggestions only.",
      text: "Then let it ask you first, or run routine work by itself, inside your rules.",
      say: "Start with suggestions only. Let it ask you first, or run routine work by itself, inside your rules.",
    },
    {
      start: 71.875,
      title: "See what changes before you save.",
      text: "Tap a level. A preview of every change comes first.",
      say: "Before anything is saved, you see exactly what it will change.",
    },
    {
      start: 76.25,
      title: "One button pauses everything.",
      text: "Nothing new goes out until you lift the pause.",
      say: "And if you ever want to stop, one button pauses everything.",
    },
    // Step three: every day.
    {
      start: 80,
      title: "Step three: your daily check-in.",
      text: "For the start, or while you keep control. The top level acts on its own, within your limits.",
      say: "Step three: your daily check-in. You need it at the start, or while you keep control.",
    },
    {
      start: 85,
      title: "Open Home. See what's waiting.",
      text: "Your AI team plans, writes and checks the work.",
      say: "Open Home, and see what's waiting for your yes.",
    },
    {
      start: 88.125,
      title: "Approve with one click.",
      text: "Read the post exactly as it will go out.",
      say: "Read the post, exactly as it will go out. Then approve it with one click.",
    },
    {
      start: 93.125,
      title: "Another day? Just drag it.",
      text: "Drop the post on a new date. It keeps its time.",
      say: "Want a post on another day? Just drag it to a new date on the calendar.",
    },
    // Step four: every week.
    {
      start: 97.5,
      title: "Every week: look at the numbers.",
      text: "Your key numbers, and a fix for any that drop.",
      say: "And once a week, look at the numbers.",
    },
    {
      start: 100,
      title: "See what's growing, and what isn't.",
      text: "Your key numbers, against the days before.",
      say: "See what's growing, and what isn't.",
    },
    {
      start: 102.5,
      title: "A number dropped? Fix it from here.",
      text: "See where it fell, and places to start.",
      say: "And if a number drops, one click shows where it fell, and what you can do about it.",
    },
    // The result.
    {
      start: 107.5,
      title: "A whole month, planned.",
      text: "Every week and every weekend, on your calendar.",
      say: "A whole month of posts, planned and ready.",
    },
    {
      start: 110,
      title: "Every post, checked before it goes out.",
      text: "Against your own rules.",
      say: "Every post checked before it goes out.",
    },
    {
      start: 112.5,
      title: "A quiet Home that says: all clear.",
      text: "Nothing waiting for you.",
      say: "And a quiet Home that says: all clear.",
    },
    {
      start: 115,
      title: "Marketing that runs itself.",
      text: SITE_NAME,
      say: `${SITE_NAME}! Marketing that runs itself! Start growing today.`,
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
    say: "Welcome to AutoGrow X, your entire marketing department, on autopilot! You set the goals and the budgets, and your AI team takes care of everything else.",
    audio: "/landing/tour/welcome.mp3",
  },
  {
    target: "pain-title",
    label: "The problem",
    say: "Marketing never stops. A post to write. Comments to answer. Ads to watch. A website to keep fresh.",
    audio: "/landing/tour/never-stops.mp3",
  },
  {
    target: "everywhere-title",
    label: "Everywhere",
    say: "Every channel wants something, every single day. And when the month ends, it's hard to say what actually worked.",
    audio: "/landing/tour/everywhere.mp3",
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
    target: "more-title",
    label: "And many more",
    say: "And many more. Pictures, short videos, ads: all handled. You get the idea!",
    audio: "/landing/tour/more.mp3",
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
