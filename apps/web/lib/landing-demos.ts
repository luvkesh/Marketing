/**
 * Words and small sums behind the landing page's interactive examples
 * (components/landing-demos.tsx). Everything here is an example for a made-up business and
 * is labelled "Example" on the page: no real customer's data, no measured results. Each
 * example shows how a working part of the app behaves; none of them calls the app.
 */

/* ---------- Plan: one goal in, a month out ---------- */

export type BusinessId = "travel" | "hotel" | "boutique" | "salon";
export type GoalId = "sales" | "enquiries" | "visits";

export type Business = {
  id: BusinessId;
  label: string;
  offer: string;
  season: string;
  proof: string;
  question: string;
};

export const BUSINESSES: Business[] = [
  {
    id: "travel",
    label: "Travel agency",
    offer: "weekend getaways",
    season: "the long weekend",
    proof: "a traveller's story",
    question: "When is the best time to visit Kerala?",
  },
  {
    id: "hotel",
    label: "Hotel",
    offer: "winter stays",
    season: "New Year's Eve",
    proof: "a guest's story",
    question: "Is breakfast included?",
  },
  {
    id: "boutique",
    label: "Clothing shop",
    offer: "the festive collection",
    season: "wedding season",
    proof: "a customer's look",
    question: "How do I pick the right size?",
  },
  {
    id: "salon",
    label: "Salon",
    offer: "bridal packages",
    season: "the festive rush",
    proof: "a before and after",
    question: "How early should I book?",
  },
];

export const GOALS: { id: GoalId; label: string }[] = [
  { id: "sales", label: "More sales" },
  { id: "enquiries", label: "More enquiries" },
  { id: "visits", label: "More website visits" },
];

export type PlanItem = { day: number; channel: string; title: string; why: string };

type Template = { day: number; channel: string; title: (b: Business) => string; why: string };

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

const TEMPLATES: Record<GoalId, Template[]> = {
  sales: [
    { day: 2, channel: "Instagram", title: (b) => `Spotlight: ${b.offer}`, why: "Puts what you sell in front of people first." },
    { day: 5, channel: "Email", title: (b) => `${cap(b.offer)}, for people who bought before`, why: "Past buyers are the likeliest to buy again." },
    { day: 9, channel: "WhatsApp", title: (b) => `Early word on ${b.season}`, why: "Reaches people who agreed to hear from you." },
    { day: 13, channel: "Instagram", title: (b) => `${cap(b.proof)}`, why: "Proof from a real customer, with their permission." },
    { day: 18, channel: "Website", title: (b) => `A page for ${b.season}`, why: "Gives every post and ad one place to send people." },
    { day: 23, channel: "Ads", title: (b) => `${cap(b.offer)}, inside your budget limit`, why: "Paid reach, capped at the amount you set." },
    { day: 27, channel: "Email", title: () => "Last call before the month ends", why: "A reminder for people who looked and left." },
  ],
  enquiries: [
    { day: 1, channel: "Website", title: (b) => `Answer page: "${b.question}"`, why: "The question people ask most, answered on your site." },
    { day: 4, channel: "Instagram", title: (b) => `Ask us anything about ${b.offer}`, why: "Invites the questions that turn into enquiries." },
    { day: 8, channel: "WhatsApp", title: () => "Message us, with one tap", why: "The shortest road from interest to a conversation." },
    { day: 12, channel: "Facebook", title: (b) => `${cap(b.proof)}`, why: "Shows what happens after someone gets in touch." },
    { day: 16, channel: "Email", title: (b) => `Planning for ${b.season}? Start here`, why: "Arrives early, while people are still deciding." },
    { day: 21, channel: "Ads", title: () => "Enquiry ad, inside your budget limit", why: "Paid reach, capped at the amount you set." },
    { day: 26, channel: "Instagram", title: (b) => `Three things to know about ${b.offer}`, why: "Clears doubts before they stop an enquiry." },
  ],
  visits: [
    { day: 2, channel: "Website", title: (b) => `Guide: "${b.question}"`, why: "A page written for a search people already make." },
    { day: 6, channel: "Website", title: (b) => `Everything about ${b.offer}`, why: "One strong page instead of five thin ones." },
    { day: 10, channel: "Instagram", title: () => "A teaser that links to the guide", why: "Social sends readers to the page that keeps them." },
    { day: 14, channel: "Website", title: (b) => `Getting ready for ${b.season}`, why: "Published early, so search engines find it in time." },
    { day: 19, channel: "Email", title: () => "This month's most-read page", why: "Brings back people who already know you." },
    { day: 24, channel: "Website", title: () => "Fixes for slow or hard-to-find pages", why: "Drafted for you, live only after checks and your yes." },
    { day: 28, channel: "Facebook", title: (b) => `${cap(b.proof)}, with a link`, why: "A story that earns the click." },
  ],
};

/** The example month for one kind of business and one goal. */
export function examplePlan(business: BusinessId, goal: GoalId): PlanItem[] {
  const b = BUSINESSES.find((x) => x.id === business) ?? BUSINESSES[0]!;
  return TEMPLATES[goal].map((t) => ({ day: t.day, channel: t.channel, title: t.title(b), why: t.why }));
}

/* ---------- Create: one message, your voice, every channel ---------- */

export type ToneId = "warm" | "premium" | "playful";
export type FormatId = "instagram" | "email" | "whatsapp";

export const TONES: { id: ToneId; label: string }[] = [
  { id: "warm", label: "Warm" },
  { id: "premium", label: "Premium" },
  { id: "playful", label: "Playful" },
];

export const FORMATS: { id: FormatId; label: string }[] = [
  { id: "instagram", label: "Instagram" },
  { id: "email", label: "Email" },
  { id: "whatsapp", label: "WhatsApp" },
];

/** The brief every version below is written from. */
export const VOICE_BRIEF = "Monsoon trips to Kerala are open for booking.";

export const VOICE_SAMPLES: Record<ToneId, Record<FormatId, string>> = {
  warm: {
    instagram:
      "The rain is on its way, and Kerala is never greener. Our monsoon trips are open. Come sit by the backwaters with a cup of chai. We'll plan the rest.",
    email:
      "Hello from Sunrise Holidays. Every year, the first rain turns Kerala into something special, and we would love for you to see it. Our monsoon trips are now open for booking.",
    whatsapp:
      "Hi! Our Kerala monsoon trips are open for booking. Shall we send you the plan for this year?",
  },
  premium: {
    instagram:
      "Kerala, at its most private. The monsoon season opens today: quiet backwaters, unhurried days, every detail arranged.",
    email:
      "The monsoon season is now open. A small number of Kerala journeys, planned around stillness: a houseboat of your own, and time that belongs to you.",
    whatsapp:
      "Good evening. Our Kerala monsoon journeys are now open. May we share the itinerary with you?",
  },
  playful: {
    instagram:
      "Plot twist: the right time for Kerala is when it rains. Monsoon trips are open. Pack a raincoat. Leave the to-do list.",
    email:
      "It's raining. It's pouring. Kerala is glorious. Our monsoon trips just opened, and yes, the houseboat has a roof.",
    whatsapp:
      "Rain check? More like rain, check! Kerala monsoon trips are open. Want the plan?",
  },
};

/** The checks a draft passes in the app before anyone is asked to approve it. */
export const VOICE_CHECKS = ["Sounds like your brand", "Only approved statements", "Right length for the channel"];

/* ---------- Publish: out on every channel, confirmed live ---------- */

export const PUBLISH_CHANNELS = ["Instagram", "Facebook", "Website", "Email", "WhatsApp"] as const;
export const PUBLISH_STAGES = ["Ready", "Sending", "Waiting for the platform", "Confirmed live"] as const;

/** Where a channel is at a tick of the example: each one starts a beat after the one before. */
export function publishStage(tick: number, channel: number): number {
  return Math.max(0, Math.min(PUBLISH_STAGES.length - 1, tick - channel));
}

/* ---------- Advertise: a limit that holds ---------- */

export const BUDGET_MIN = 10_000;
export const BUDGET_MAX = 200_000;
export const BUDGET_STEP = 5_000;
export const BUDGET_DAYS = 30;

/** Whole rupees with Indian digit grouping, such as ₹1,50,000. */
export function rupees(amount: number): string {
  return `₹${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(amount)}`;
}

/**
 * The example month's spend by day `day` (1 to 30). The ads in the example would like to
 * spend a fifth more than the limit; what is spent never passes it.
 */
export function exampleSpend(limit: number, day: number): { spent: number; wanted: number; held: boolean } {
  const d = Math.max(0, Math.min(BUDGET_DAYS, day));
  const wanted = Math.round((limit * 1.2 * d) / BUDGET_DAYS);
  return { spent: Math.min(wanted, limit), wanted, held: wanted > limit };
}

/** Asking for more money: allowed only while the total stays inside the limit. */
export function mayIncrease(limit: number, spent: number, extra: number): boolean {
  return spent + extra <= limit;
}

/* ---------- Measure: numbers with receipts ---------- */

export type Proof = {
  id: string;
  label: string;
  value: string;
  kind: "Measured" | "Calculated" | "Not available";
  source: string;
  how: string;
};

export const PROOFS: Proof[] = [
  {
    id: "visits",
    label: "Website visits",
    value: "4,820",
    kind: "Measured",
    source: "Your Google Analytics account",
    how: "Read straight from your account. Nothing added, nothing rounded up.",
  },
  {
    id: "cost",
    label: "Cost per enquiry",
    value: "₹212",
    kind: "Calculated",
    source: "Ad spend from your ad accounts, enquiries from your own records",
    how: "Spend divided by enquiries, for the same days. The sum is shown, so you can check it.",
  },
  {
    id: "sales",
    label: "Sales from email",
    value: "Not available",
    kind: "Not available",
    source: "No order records are connected yet",
    how: "A missing number is never shown as zero. It tells you what is missing and how to fix it.",
  },
];

/* ---------- Control: how much it does alone ---------- */

export type ModeId = "suggest" | "ask" | "alone";

export const MODES: { id: ModeId; label: string }[] = [
  { id: "suggest", label: "Suggest" },
  { id: "ask", label: "Ask first" },
  { id: "alone", label: "Act alone" },
];

export type ControlRow = {
  id: string;
  label: string;
  start: ModeId;
  then: Record<ModeId, string>;
  /** Set where the app never acts alone, whatever the setting: the reason, in a few words. */
  locked?: string;
};

export const CONTROL_ROWS: ControlRow[] = [
  {
    id: "posts",
    label: "Publish posts",
    start: "alone",
    then: {
      suggest: "It drafts the post and shows it to you. Publishing stays with you.",
      ask: "It gets the post ready, then waits for your yes.",
      alone: "It publishes on schedule, then tells you it is live.",
    },
  },
  {
    id: "replies",
    label: "Reply to customers",
    start: "suggest",
    locked: "Always a person",
    then: {
      suggest: "It sorts each comment and drafts a reply. A person edits it and presses send, every time.",
      ask: "It sorts each comment and drafts a reply. A person edits it and presses send, every time.",
      alone: "It sorts each comment and drafts a reply. A person edits it and presses send, every time.",
    },
  },
  {
    id: "budgets",
    label: "Change ad budgets",
    start: "ask",
    then: {
      suggest: "It tells you where money would work harder. You make the change.",
      ask: "It proposes the change with its reasons, then waits for your yes.",
      alone: "It moves money inside your limit, and writes down every change.",
    },
  },
];

export const PAUSED_LINE = "Paused. Nothing goes out until you switch it back on.";

/* ---------- Set it up, once (the film's step one) ---------- */

/** The four parts of setup, as the app's setup wizard runs them. */
export const SETUP_STAGES = ["Your website", "Check the answers", "Your goals", "Your accounts"] as const;

/** What the reading screen says while it reads, in the app's own words. */
export const SETUP_READING = [
  "Found your website",
  "Looking for your pages",
  "Picking out your name, colours, logo and products",
  "Filling in your answers",
] as const;

/** The answers the example fills in from the made-up website. */
export const SETUP_ANSWERS = [
  { id: "name", label: "Business name", value: "Sunrise Holidays" },
  { id: "sell", label: "What you sell", value: "Holiday packages to Kerala and Goa" },
  { id: "who", label: "Who buys", value: "Families and couples planning a break" },
  { id: "voice", label: "How you sound", value: "Warm and friendly" },
] as const;

/** Goals as the setup offers them; `suggested` ones start picked, as the app suggests them. */
export const SETUP_GOALS = [
  { id: "sales", label: "More sales", icon: "shopping-bag", suggested: true },
  { id: "enquiries", label: "More enquiries", icon: "messages-square", suggested: true },
  { id: "visits", label: "More website visitors", icon: "globe", suggested: false },
  { id: "known", label: "Get better known", icon: "megaphone", suggested: true },
] as const;

/** Accounts the example connects; each one opens the platform's own sign-in in the app. */
export const SETUP_ACCOUNTS = ["Instagram", "Facebook", "Google", "WhatsApp"] as const;

/* ---------- Your daily check-in (the film's step three) ---------- */

export const DAILY_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;
export const DAILY_DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] as const;

/** The post waiting on Home, exactly as it will go out. */
export const DAILY_POST = {
  channel: "Instagram",
  day: 1,
  time: "10:00",
  title: "Monsoon in Kerala",
  text: "The rain is on its way, and Kerala is never greener. Our monsoon trips are open. Come sit by the backwaters with a cup of chai.",
} as const;
