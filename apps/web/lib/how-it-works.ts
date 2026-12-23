/**
 * "How it works": the bird's-eye flow from setup to results for each channel (owner,
 * 2026-12-20: "the user needs to have a bird's eye view", "a lot more visual, less text";
 * in the menu and on Home, each business seeing its own status).
 *
 * Every channel runs the same eight steps. What each step does with a real account and with a
 * practice account is written here from what the code does today, so the page never claims
 * more than the app can do:
 * - real accounts: Instagram and Facebook read account numbers only (no posting, no comments),
 *   Google Analytics and Search Console read the site's numbers, Amazon SES sends email,
 *   Mastodon, Bluesky, Telegram, Viber, LINE and Discord (a channel's webhook) post text
 *   themselves but read no numbers or replies (mos/connectors/registry.py;
 *   publishing/capabilities.py says a person posts the rest);
 * - everything else connects to a practice account (a simulated twin, demo data only).
 * When a live connector ships, change its channel's `real` steps here and the test with it.
 */
import type { ArtName } from "@/lib/art";

export const STEPS = ["connect", "plan", "write", "check", "approve", "publish", "replies", "results"] as const;
export type Step = (typeof STEPS)[number];

/** live: works with the business's real account. practice: a practice account only. you: a
 * person does it (posts it and pastes the link). none: not a step for this channel or not
 * built. todo: waits for the business to connect an account. */
export type StepState = "live" | "practice" | "you" | "none" | "todo";

export const STEP_INFO: Record<Step, { label: string; hint: string; art: ArtName }> = {
  connect: { label: "Connect", hint: "once", art: "plug" },
  plan: { label: "Plan", hint: "on the calendar", art: "calendar" },
  write: { label: "AI writes", hint: "posts & pictures", art: "sparkles" },
  check: { label: "Checked", hint: "brand & rules", art: "shield-check" },
  approve: { label: "Approve", hint: "by a teammate", art: "badge-check" },
  publish: { label: "Goes out", hint: "checked it's live", art: "rocket" },
  replies: { label: "Replies", hint: "AI drafts, you OK", art: "messages-square" },
  results: { label: "Results", hint: "real numbers", art: "chart-column" },
};

export const STATE_LABEL: Record<StepState, string> = {
  live: "Live",
  practice: "Practice account",
  you: "You do it",
  none: "Not yet",
  todo: "Connect first",
};

type Plan = Record<Step, StepState>;
/** A few words per step, shown under its picture; a missing step shows its state's label. */
type Words = Partial<Record<Step, string>>;

export interface FlowChannel {
  key: string;
  name: string;
  /** Account channels (AccountOut.channel) that count as this channel. */
  channels: readonly string[];
  /** ChannelIcon's logo key, or a 3D picture for channels without one. */
  logo: { brand: string } | { art: ArtName };
  /** The steps with a real account connected; null when only practice accounts exist. */
  real: Plan | null;
  practice: Plan;
  words: Words;
  /** What is still missing before it works with a real account, in a business owner's words,
   * shown after "To go live:"; empty when it is live already. */
  toGoLive: string;
  /** The page where its work happens. */
  page: string;
}

const P = (s: string): Plan => {
  const parts = s.split(" ") as StepState[];
  return Object.fromEntries(STEPS.map((step, i) => [step, parts[i]])) as Plan;
};

const PRACTICE = P("practice live live live live practice practice practice");
const SOCIAL_REAL = P("live live live live live you practice live");
/** Posts itself with a pasted token, but reads no replies or numbers yet. */
const POSTS_ONLY = P("live live live live live live none none");

export const FLOW_CHANNELS: readonly FlowChannel[] = [
  {
    key: "instagram",
    name: "Instagram",
    channels: ["instagram"],
    logo: { brand: "instagram" },
    real: SOCIAL_REAL,
    practice: PRACTICE,
    words: { connect: "Meta sign-in", write: "Caption + picture", publish: "You post, paste link", results: "Account numbers" },
    toGoLive: "we're finishing our link with Meta, so posts can go out by themselves",
    page: "calendar",
  },
  {
    key: "facebook",
    name: "Facebook",
    channels: ["facebook"],
    logo: { brand: "facebook" },
    real: SOCIAL_REAL,
    practice: PRACTICE,
    words: { connect: "Pick your Page", publish: "You post, paste link", results: "Page numbers" },
    toGoLive: "we're finishing our link with Meta, so posts can go out by themselves",
    page: "calendar",
  },
  {
    key: "linkedin",
    name: "LinkedIn",
    channels: ["linkedin"],
    logo: { brand: "linkedin" },
    real: null,
    practice: PRACTICE,
    words: { publish: "Posts itself; articles by you" },
    toGoLive: "we're finishing our link with LinkedIn",
    page: "calendar",
  },
  {
    key: "youtube",
    name: "YouTube",
    channels: ["youtube"],
    logo: { brand: "youtube" },
    real: null,
    practice: PRACTICE,
    words: { write: "Title + short video", publish: "Uploads itself; live by you" },
    toGoLive: "we're finishing our link with YouTube, so videos can upload by themselves",
    page: "calendar",
  },
  {
    key: "x",
    name: "X",
    channels: ["x"],
    logo: { brand: "x" },
    real: null,
    practice: PRACTICE,
    words: { write: "Fits 280 characters" },
    toGoLive: "we're finishing our link with X",
    page: "calendar",
  },
  {
    key: "email",
    name: "Email",
    channels: ["email"],
    logo: { art: "mail" },
    real: P("live live live live live live none live"),
    practice: P("practice live live live live practice none practice"),
    words: {
      connect: "Your sending domain",
      write: "Two subject lines",
      check: "Only subscribers",
      publish: "Sends itself",
      replies: "Land in your mailbox",
      results: "Opens & clicks",
    },
    toGoLive: "",
    page: "email",
  },
  {
    key: "whatsapp",
    name: "WhatsApp",
    channels: ["whatsapp"],
    logo: { brand: "whatsapp" },
    real: null,
    practice: PRACTICE,
    words: { write: "Template", check: "Cost shown first", replies: "AI sales assistant" },
    toGoLive: "we're finishing our link with WhatsApp",
    page: "whatsapp",
  },
  {
    key: "website",
    name: "Website",
    channels: ["website", "organic_search"],
    logo: { art: "globe" },
    // Google Analytics and Search Console read the real site; changing it is practice only.
    real: P("live live live live live practice none live"),
    practice: P("practice live live live live practice none practice"),
    words: {
      connect: "Google sign-in",
      plan: "Search ideas",
      write: "Page changes",
      check: "Safe pages locked",
      publish: "Practice site, can undo",
      results: "Visits & clicks",
    },
    toGoLive: "we're finishing the link that lets us change your real website; for now changes go to a practice copy",
    page: "website",
  },
  {
    key: "listing",
    name: "Google listing",
    channels: ["google_business"],
    logo: { brand: "google" },
    real: null,
    practice: PRACTICE,
    words: { plan: "Offers & hours", write: "Offer post", replies: "Review replies" },
    toGoLive: "we're finishing our link with your Google listing",
    page: "listing",
  },
  {
    key: "ads",
    name: "Ads",
    channels: ["meta_ads", "google_ads"],
    logo: { art: "megaphone" },
    real: null,
    practice: P("practice live live live live practice none practice"),
    words: { plan: "Spend limit", write: "AI media buyer", check: "Can't overspend", results: "Money page" },
    toGoLive: "we're finishing our links with Meta and Google Ads",
    page: "ads",
  },
  {
    key: "mastodon",
    name: "Mastodon",
    channels: ["mastodon"],
    logo: { brand: "mastodon" },
    real: POSTS_ONLY,
    // No practice account exists for Mastodon: until one is connected, it waits.
    practice: P("todo live live live live todo none none"),
    words: { connect: "Paste a token", write: "Fits 500 characters", publish: "Posts itself, text only" },
    toGoLive: "",
    page: "calendar",
  },
  {
    key: "bluesky",
    name: "Bluesky",
    channels: ["bluesky"],
    logo: { brand: "bluesky" },
    real: POSTS_ONLY,
    // No practice account exists for Bluesky: until an account is connected, it waits.
    practice: P("todo live live live live todo none none"),
    words: { connect: "Paste an app password", write: "Fits 300 characters", publish: "Posts itself, links work" },
    toGoLive: "",
    page: "calendar",
  },
  {
    key: "telegram",
    name: "Telegram",
    channels: ["telegram"],
    logo: { brand: "telegram" },
    real: POSTS_ONLY,
    // No practice account exists for Telegram: until a channel is connected, it waits.
    practice: P("todo live live live live todo none none"),
    words: { connect: "Paste your bot's token", write: "Channel post", publish: "Posts itself, text only" },
    toGoLive: "",
    page: "calendar",
  },
  {
    key: "viber",
    name: "Viber",
    channels: ["viber"],
    logo: { brand: "viber" },
    real: POSTS_ONLY,
    // No practice account exists for Viber: until a channel is connected, it waits.
    practice: P("todo live live live live todo none none"),
    words: { connect: "Paste your channel's token", write: "Channel post", publish: "Posts itself, can't undo" },
    toGoLive: "",
    page: "calendar",
  },
  {
    key: "line",
    name: "LINE",
    channels: ["line"],
    logo: { brand: "line" },
    real: POSTS_ONLY,
    // No practice account exists for LINE: until an account is connected, it waits.
    practice: P("todo live live live live todo none none"),
    words: { connect: "Paste your channel token", write: "Message to friends", publish: "Sends to every friend" },
    toGoLive: "",
    page: "calendar",
  },
  {
    key: "discord",
    name: "Discord",
    channels: ["discord"],
    logo: { brand: "discord" },
    real: POSTS_ONLY,
    practice: PRACTICE,
    words: { connect: "Paste a webhook link", plan: "Your channel's posts", publish: "Posts itself, text only" },
    toGoLive: "",
    page: "calendar",
  },
  {
    key: "communities",
    name: "Reddit",
    channels: ["reddit"],
    logo: { brand: "reddit" },
    real: null,
    practice: PRACTICE,
    words: { plan: "Finds threads", write: "Helpful reply", replies: "Follow-ups" },
    toGoLive: "",
    page: "conversations",
  },
];

/**
 * The words on a row's link to the page where its work happens. Social posts are planned in
 * the Calendar, so that link says so instead of promising a page about the channel itself.
 */
export function pageLinkLabel(channel: Pick<FlowChannel, "name" | "page">): string {
  if (channel.page === "calendar") return `Plan ${channel.name} posts in the Calendar`;
  if (channel.page === "conversations") return `Open Conversations`;
  return `Open ${channel.name}`;
}

/** What someone who may not connect accounts sees in place of "Connect …". */
export const ASK_TO_CONNECT = "Ask your Super Admin or an admin to connect it under Connected accounts.";

/** Channels with no flow in the app yet. */
export const NOT_YET = ["Threads", "Pinterest", "Snapchat"] as const;

export type Connection = "real" | "practice" | "broken" | "none";

export interface AccountLike {
  channel: string;
  data_realm: string;
  status: string;
}

/** How the business is connected to a channel: a real account wins over a practice one, and
 * accounts that exist but are not connected (expired, failed) need fixing. Revoked accounts
 * do not count. */
export function connectionOf(channel: FlowChannel, accounts: readonly AccountLike[]): Connection {
  const mine = accounts.filter((a) => channel.channels.includes(a.channel) && a.status !== "revoked");
  const connected = mine.filter((a) => a.status === "connected");
  if (connected.some((a) => a.data_realm === "live") && channel.real) return "real";
  if (connected.length) return "practice";
  return mine.length ? "broken" : "none";
}

/** Each step's state for this business. Planning, writing, checks and approvals always work;
 * the rest waits for an account. */
export function stepsFor(channel: FlowChannel, connection: Connection): StepState[] {
  if (connection === "real" && channel.real) return STEPS.map((s) => channel.real![s]);
  if (connection === "practice") return STEPS.map((s) => channel.practice[s]);
  return STEPS.map((s) =>
    s === "plan" || s === "write" || s === "check" || s === "approve"
      ? "live"
      : channel.practice[s] === "none"
        ? "none"
        : "todo",
  );
}

export const CONNECTION_LABEL: Record<Connection, string> = {
  real: "Connected",
  practice: "Practice account",
  broken: "Reconnect",
  none: "Not connected",
};

/** The words under a step's picture. */
export function stepWords(channel: FlowChannel, step: Step, state: StepState): string {
  if (state === "todo") return STATE_LABEL.todo;
  return channel.words[step] ?? STATE_LABEL[state];
}

export interface FlowRow {
  channel: FlowChannel;
  connection: Connection;
  steps: StepState[];
  /** Whether a real account can be connected here now; null when not known. When false, only a
   * practice account can be connected, so the row does not offer to connect the real one. */
  realOpen: boolean | null;
}

export interface ConnectorLike {
  channel: string;
  simulated: boolean;
  connectable: boolean;
}

/** A real (not practice) account of this channel can be connected now. */
export function realOpen(channel: FlowChannel, connectors: readonly ConnectorLike[]): boolean {
  return (
    channel.real !== null && connectors.some((c) => channel.channels.includes(c.channel) && !c.simulated && c.connectable)
  );
}

export function flowRows(accounts: readonly AccountLike[], connectors?: readonly ConnectorLike[]): FlowRow[] {
  return FLOW_CHANNELS.map((channel) => {
    const connection = connectionOf(channel, accounts);
    return {
      channel,
      connection,
      steps: stepsFor(channel, connection),
      realOpen: connectors ? realOpen(channel, connectors) : null,
    };
  });
}

/** Rows for Home: connected channels first (real, then practice, then to fix), then the rest. */
export function homeRows(rows: readonly FlowRow[], limit: number): FlowRow[] {
  const rank: Record<Connection, number> = { real: 0, practice: 1, broken: 2, none: 3 };
  return [...rows].sort((a, b) => rank[a.connection] - rank[b.connection]).slice(0, limit);
}
