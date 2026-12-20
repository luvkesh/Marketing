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
  /** The made-up business's name and handle, shown on its example posts. */
  brand: string;
  handle: string;
  /** What a buyer taps on a post, in this trade's own words. */
  buy: string;
};

export const BUSINESSES: Business[] = [
  {
    id: "travel",
    label: "Travel agency",
    offer: "weekend getaways",
    season: "the long weekend",
    proof: "a traveller's story",
    question: "When is the best time to visit Kerala?",
    brand: "Sunrise Holidays",
    handle: "sunriseholidays",
    buy: "Book your trip",
  },
  {
    id: "hotel",
    label: "Hotel",
    offer: "winter stays",
    season: "New Year's Eve",
    proof: "a guest's story",
    question: "Is breakfast included?",
    brand: "Hill View Hotel",
    handle: "hillviewhotel",
    buy: "Book your stay",
  },
  {
    id: "boutique",
    label: "Clothing shop",
    offer: "the festive collection",
    season: "wedding season",
    proof: "a customer's look",
    question: "How do I pick the right size?",
    brand: "Rang Boutique",
    handle: "rangboutique",
    buy: "Shop the look",
  },
  {
    id: "salon",
    label: "Salon",
    offer: "bridal packages",
    season: "the festive rush",
    proof: "a before and after",
    question: "How early should I book?",
    brand: "Glow Studio",
    handle: "glowstudio",
    buy: "Book a slot",
  },
];

export const GOALS: { id: GoalId; label: string }[] = [
  { id: "sales", label: "More sales" },
  { id: "enquiries", label: "More enquiries" },
  { id: "visits", label: "More website visits" },
];

/** Which of the business's example pictures a post goes out with; none for work that is not a post. */
export type PicKind = "offer" | "season" | "proof" | "guide" | "deal" | "ad" | "team" | "chat";

/** An example picture: made-up photos for the example plan only, never a customer's work. */
export type PlanPicture = { src: string; alt: string };

/** The finished post as it goes out: words on the picture and the button under it. */
export type PlanPost = { headline: string; line: string; cta: string };

export type PlanItem = {
  day: number;
  channel: string;
  title: string;
  why: string;
  picture?: PlanPicture;
  post?: PlanPost;
  brand: string;
  handle: string;
  /** The business's profile picture on its posts. */
  avatar: string;
};

type Template = {
  day: number;
  channel: string;
  title: (b: Business) => string;
  why: string;
  pic?: PicKind;
  post?: (b: Business) => PlanPost;
};

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

const TEMPLATES: Record<GoalId, Template[]> = {
  sales: [
    { day: 2, channel: "Instagram", title: (b) => `Spotlight: ${b.offer}`, why: "Puts what you sell in front of people first.", pic: "offer", post: (b) => ({ headline: cap(b.offer), line: "Picked for this month", cta: b.buy }) },
    { day: 5, channel: "Email", title: (b) => `${cap(b.offer)}, for people who bought before`, why: "Past buyers are the likeliest to buy again.", pic: "deal", post: (b) => ({ headline: "Welcome back", line: `${cap(b.offer)}, saved for you first`, cta: b.buy }) },
    { day: 9, channel: "WhatsApp", title: (b) => `Early word on ${b.season}`, why: "Reaches people who agreed to hear from you.", pic: "season", post: (b) => ({ headline: `${cap(b.season)} is coming`, line: "Be the first to plan it", cta: "Reply to book" }) },
    { day: 13, channel: "Instagram", title: (b) => `${cap(b.proof)}`, why: "Proof from a real customer, with their permission.", pic: "proof", post: (b) => ({ headline: cap(b.proof), line: "Shared with their permission", cta: "See the story" }) },
    { day: 18, channel: "Website", title: (b) => `A page for ${b.season}`, why: "Gives every post and ad one place to send people.", pic: "ad", post: (b) => ({ headline: `${cap(b.season)}, all on one page`, line: "Everything you need to decide", cta: b.buy }) },
    { day: 23, channel: "Ads", title: (b) => `${cap(b.offer)}, inside your budget limit`, why: "Paid reach, capped at the amount you set.", pic: "ad", post: (b) => ({ headline: cap(b.offer), line: "Made for people near you", cta: b.buy }) },
    { day: 27, channel: "Email", title: () => "Last call before the month ends", why: "A reminder for people who looked and left.", pic: "deal", post: (b) => ({ headline: "Last call", line: `${cap(b.offer)}, before the month ends`, cta: b.buy }) },
  ],
  enquiries: [
    { day: 1, channel: "Website", title: (b) => `Answer page: "${b.question}"`, why: "The question people ask most, answered on your site.", pic: "guide", post: (b) => ({ headline: b.question, line: "Answered by our team", cta: "Read the answer" }) },
    { day: 4, channel: "Instagram", title: (b) => `Ask us anything about ${b.offer}`, why: "Invites the questions that turn into enquiries.", pic: "team", post: (b) => ({ headline: `Ask us about ${b.offer}`, line: "A real person replies", cta: "Send a message" }) },
    { day: 8, channel: "WhatsApp", title: () => "Message us, with one tap", why: "The shortest road from interest to a conversation.", pic: "chat", post: () => ({ headline: "Questions? Just message us", line: "One tap, no forms", cta: "Message us" }) },
    { day: 12, channel: "Facebook", title: (b) => `${cap(b.proof)}`, why: "Shows what happens after someone gets in touch.", pic: "proof", post: (b) => ({ headline: "It started with one question", line: cap(b.proof), cta: "Ask us yours" }) },
    { day: 16, channel: "Email", title: (b) => `Planning for ${b.season}? Start here`, why: "Arrives early, while people are still deciding.", pic: "guide", post: (b) => ({ headline: `Planning for ${b.season}?`, line: "Tell us what you have in mind", cta: "Get in touch" }) },
    { day: 21, channel: "Ads", title: () => "Enquiry ad, inside your budget limit", why: "Paid reach, capped at the amount you set.", pic: "chat", post: (b) => ({ headline: "Talk to us before you decide", line: `Advice on ${b.offer}, from our team`, cta: "Send a message" }) },
    { day: 26, channel: "Instagram", title: (b) => `Three things to know about ${b.offer}`, why: "Clears doubts before they stop an enquiry.", pic: "team", post: (b) => ({ headline: `Three things to know about ${b.offer}`, line: "Ask us the fourth", cta: "Ask a question" }) },
  ],
  visits: [
    { day: 2, channel: "Website", title: (b) => `Guide: "${b.question}"`, why: "A page written for a search people already make.", pic: "guide", post: (b) => ({ headline: b.question, line: "Our full guide", cta: "Read the guide" }) },
    { day: 6, channel: "Website", title: (b) => `Everything about ${b.offer}`, why: "One strong page instead of five thin ones.", pic: "offer", post: (b) => ({ headline: `Everything about ${b.offer}`, line: "One page, all you need", cta: "Read more" }) },
    { day: 10, channel: "Instagram", title: () => "A teaser that links to the guide", why: "Social sends readers to the page that keeps them.", pic: "ad", post: (b) => ({ headline: "New on our site", line: `The guide to ${b.offer}`, cta: "Link in bio" }) },
    { day: 14, channel: "Website", title: (b) => `Getting ready for ${b.season}`, why: "Published early, so search engines find it in time.", pic: "season", post: (b) => ({ headline: `Getting ready for ${b.season}`, line: "Read it before the rush", cta: "Read the guide" }) },
    { day: 19, channel: "Email", title: () => "This month's most-read page", why: "Brings back people who already know you.", pic: "deal", post: (b) => ({ headline: "This month's most-read page", line: `All about ${b.offer}`, cta: "Read it" }) },
    { day: 24, channel: "Website", title: () => "Fixes for slow or hard-to-find pages", why: "Drafted for you, live only after checks and your yes." },
    { day: 28, channel: "Facebook", title: (b) => `${cap(b.proof)}, with a link`, why: "A story that earns the click.", pic: "proof", post: (b) => ({ headline: `${cap(b.proof)}, in full`, line: "The whole story is on our site", cta: "Read the story" }) },
  ],
};

/** What each example picture shows (its alt text). The files are public/landing/plan/<business>-<kind>.webp. */
export const PLAN_PICTURES: Record<BusinessId, Record<PicKind, string>> = {
  travel: {
    offer: "A houseboat on the Kerala backwaters at sunset",
    season: "A packed weekend bag and sunglasses on a car seat",
    proof: "A traveller with arms open on a green tea-garden hillside",
    guide: "A map of Kerala, a compass and a cup of coffee",
    deal: "A resort pool above the sea in Goa",
    ad: "A couple watching sunrise above the clouds",
    team: "A travel consultant helping a customer plan a trip",
    chat: "A phone with trip photos beside a passport",
  },
  hotel: {
    offer: "A cosy hotel room with warm blankets and a view of misty hills",
    season: "A hotel terrace with candlelit tables and New Year fireworks",
    proof: "A guest with a cup of tea on a balcony above the hotel pool",
    guide: "A breakfast tray in bed with idli, dosa, fruit and coffee",
    deal: "A hotel reception desk with flowers and a brass bell",
    ad: "A calm hotel spa room with candles and orchids",
    team: "A smiling concierge at the hotel front desk",
    chat: "A guest with a phone by a window with a mountain view",
  },
  boutique: {
    offer: "A rack of embroidered festive kurtas and lehengas",
    season: "A red silk saree with bangles and marigold flowers",
    proof: "A customer twirling in an emerald festive kurta set",
    guide: "A measuring tape beside folded kurtas in different sizes",
    deal: "A gold-embroidered dupatta in a gift box",
    ad: "A boutique window with festive outfits on display",
    team: "A stylist showing a festive kurta to a customer",
    chat: "A phone with outfit photos beside fabric swatches",
  },
  salon: {
    offer: "A bride with mehendi and a bouquet of roses",
    season: "A salon decorated with diyas and marigold garlands",
    proof: "A finished braided bridal hairstyle with jasmine flowers",
    guide: "An open appointment book on the salon's front desk",
    deal: "Makeup brushes, lipsticks and rose petals on marble",
    ad: "A stylist blow-drying a client's long hair",
    team: "A smiling stylist beside a salon chair",
    chat: "A client with freshly styled hair smiling at her phone",
  },
};

/** The example month for one kind of business and one goal. */
export function examplePlan(business: BusinessId, goal: GoalId): PlanItem[] {
  const b = BUSINESSES.find((x) => x.id === business) ?? BUSINESSES[0]!;
  return TEMPLATES[goal].map((t) => ({
    day: t.day,
    channel: t.channel,
    title: t.title(b),
    why: t.why,
    brand: b.brand,
    handle: b.handle,
    avatar: `/landing/plan/${b.id}-offer.webp`,
    ...(t.pic ? { picture: { src: `/landing/plan/${b.id}-${t.pic}.webp`, alt: PLAN_PICTURES[b.id][t.pic] } } : {}),
    ...(t.post ? { post: t.post(b) } : {}),
  }));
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
    how: "₹59,360 spent ÷ 280 enquiries = ₹212, for the same 28 days. The sum is shown, so you can check it.",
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
  { id: "sell", label: "What you sell", value: "Kerala and Goa holidays" },
  { id: "who", label: "Who buys", value: "Families and couples" },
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
