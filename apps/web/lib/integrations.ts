import type { Tone } from "@mos/ui";
import { count } from "@/lib/numbers";
import { safeReturnTo } from "@/lib/session";
import { defaultWindow } from "./periods";

const NAMES: Record<string, string> = {
  ga4: "Google Analytics 4",
  search_console: "Google Search Console",
  facebook_pages: "Facebook Pages",
  google_ads: "Google Ads",
  instagram: "Instagram",
  amazon_ses: "Amazon SES",
  mastodon: "Mastodon",
  bluesky: "Bluesky",
  telegram: "Telegram",
  viber: "Viber",
  line: "LINE",
  discord: "Discord",
  simulated_instagram: "Simulated Instagram",
  simulated_facebook: "Simulated Facebook",
  simulated_linkedin: "Simulated LinkedIn",
  simulated_x: "Simulated X",
  simulated_youtube: "Simulated YouTube",
  simulated_wordpress: "Simulated WordPress",
  simulated_shopify: "Simulated Shopify",
  simulated_webflow: "Simulated Webflow",
  simulated_web_vitals: "Simulated Core Web Vitals",
  simulated_search_console: "Simulated Search Console",
  simulated_analytics: "Simulated Google Analytics",
  simulated_whatsapp: "Simulated WhatsApp",
  simulated_meta_ads: "Simulated Meta Ads",
  simulated_google_ads: "Simulated Google Ads",
  simulated_google_business: "Simulated Google Business reviews",
  simulated_google_play: "Simulated Google Play reviews",
  simulated_app_store: "Simulated App Store reviews",
  simulated_reddit: "Simulated Reddit",
  simulated_discord: "Simulated Discord",
  simulated_hubspot: "Simulated HubSpot",
  simulated_zoho_crm: "Simulated Zoho CRM",
};

/** Platform keys whose official logo (lib/channel-brands.ts) has another key. */
const PLATFORM_LOGO: Record<string, string> = {
  ga4: "google_analytics",
  analytics: "google_analytics",
  facebook_pages: "facebook",
  meta_ads: "meta",
  whatsapp_cloud: "whatsapp",
  google_business: "google",
};

/**
 * The channel key of a platform's official logo, for ChannelLogo: "ga4" → "google_analytics",
 * "simulated_whatsapp" → "whatsapp". A platform with no logo of its own (Amazon SES, Shopify)
 * gives a key ChannelLogo draws nothing for; check with hasChannelLogo.
 */
export function platformLogo(platform: string): string {
  const bare = platform.replace(/^simulated_/, "");
  return PLATFORM_LOGO[bare] ?? bare;
}

/** "ga4" → "Google Analytics 4"; otherwise "simulated_social" → "Simulated social". */
export function platformLabel(platform: string): string {
  const named = NAMES[platform];
  if (named) return named;
  const words = platform.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * A measurement source by name and platform: "Paid social (Simulated Meta Ads)". Sources
 * made before 2026-12-22 were stored as "Paid social (simulated_meta_ads)"; the key is
 * dropped from those so neither shows it.
 */
export function sourceName(source: { name: string; connector?: string | null }): string {
  const { connector } = source;
  if (!connector) return source.name;
  const bare = source.name.endsWith(` (${connector})`) ? source.name.slice(0, -(connector.length + 3)) : source.name;
  const platform = platformLabel(connector);
  return bare === platform || bare.endsWith(`(${platform})`) ? bare : `${bare} (${platform})`;
}

/** What connecting a platform brings, in one short line for its connect tile. */
const BRINGS: Record<string, string> = {
  instagram: "Posts, carousels, reels and stories, and your account's reach.",
  facebook_pages: "Posts, photos, videos and reels on your Page, and its numbers.",
  ga4: "Visits, sign-ups and sales on your website.",
  search_console: "What people search on Google to find you.",
  google_ads: "What your Google ads spend and bring in.",
  mastodon: "Posts on your Mastodon account.",
  bluesky: "Posts on your Bluesky account.",
  telegram: "Posts in your Telegram channel.",
  viber: "Posts in your Viber channel.",
  line: "Messages to your LINE Official Account friends.",
  discord: "Posts in a channel of your Discord server.",
};

export function platformBrings(platform: string): string {
  return BRINGS[platform] ?? "Numbers and posts for this platform.";
}

/** What a sign-in lets the person pick, for "then pick your …" under the Connect button. */
const PICKS: Record<string, string> = {
  instagram: "account",
  facebook_pages: "Page",
  ga4: "website",
  search_console: "website",
  google_ads: "ad account",
};

export function signInPick(platform: string): string {
  return PICKS[platform] ?? "account";
}

/** The order platforms are offered in: the ones most businesses use first. */
const OFFER_ORDER = ["instagram", "facebook_pages", "ga4", "search_console", "google_ads", "telegram", "discord", "bluesky", "mastodon", "viber", "line"];

/**
 * The platforms a person connects themselves, with a sign-in or a pasted token, in offer
 * order: those open here first, then those not open yet, each group in OFFER_ORDER.
 */
export function connectOffers<T extends { platform: string; connectable: boolean; sign_in: string | null; token_sign_in?: unknown }>(
  connectors: T[],
): T[] {
  const rank = (c: T) => {
    const i = OFFER_ORDER.indexOf(c.platform);
    return (c.connectable ? 0 : 100) + (i === -1 ? 50 : i);
  };
  return connectors.filter((c) => c.sign_in !== null || Boolean(c.token_sign_in)).sort((a, b) => rank(a) - rank(b));
}

/** Platforms connected by typing an account ID. Those reached with a sign-in are connected
 * from the sign-in page instead, which lists the accounts the sign-in can read; those reached
 * with a pasted token from the token form (`tokenConnectable`); and Core Web Vitals services
 * from the site they read (its domain is the account). */
export function directlyConnectable<
  T extends { connectable: boolean; sign_in: string | null; web_vitals?: boolean; token_sign_in?: unknown },
>(connectors: T[]): T[] {
  return connectors.filter((c) => c.connectable && c.sign_in === null && !c.web_vitals && !c.token_sign_in);
}

/** The Account ID hint for the platform picked in "Connect an account by its ID". */
export function accountIdHint(c: { platform: string; simulated?: boolean }): string {
  if (c.platform === "amazon_ses") {
    return "Write it as region:sending domain:configuration set, for example ap-south-1:mail.example.com:marketing.";
  }
  if (c.simulated) return "Any short name you like, for example practice-1. It makes demo numbers only.";
  return "The platform's own ID for the page or account.";
}

/** Platforms a person connects by pasting a token from the platform's own settings. */
export function tokenConnectable<T extends { connectable: boolean; token_sign_in?: unknown }>(connectors: T[]): T[] {
  return connectors.filter((c) => c.connectable && Boolean(c.token_sign_in));
}

// Meta's sign-in is Facebook Login, so people see "Sign in with Facebook".
const PROVIDERS: Record<string, string> = { google: "Google", meta: "Facebook" };

export function providerLabel(provider: string): string {
  return PROVIDERS[provider] ?? provider.charAt(0).toUpperCase() + provider.slice(1);
}

/** Why a platform sign-in ended, from the API's problem code or the reason it stored. */
const SIGN_IN_MESSAGES: Record<string, string> = {
  sign_in_declined: "You did not allow access, so nothing was connected.",
  access_denied: "You did not allow access, so nothing was connected.",
  state_mismatch: "This sign-in link was not valid, so it was stopped. Start again from Connected accounts.",
  sign_in_expired: "The sign-in took too long. Start again from Connected accounts.",
  scope_missing: "Some permissions were not allowed. Sign in again and allow all of them.",
  no_accounts: "This sign-in cannot read any accounts on the platform. Sign in with another account.",
  platform_unavailable: "The platform did not respond. Try again in a few minutes.",
  sign_in_not_configured: "Sign-in for this platform is not set up here.",
  not_configured: "Sign-in for this platform is not set up here.",
  sign_in_lost: "We could not tell which sign-in this was. Start again from Connected accounts.",
  accounts_disconnected: "You disconnected the accounts from this sign-in, so it can't connect more.",
};

/** Whether accounts can still be connected from a sign-in. */
export function signInOpen(signIn: { status: string; expires_at: string }, now: Date): boolean {
  return signIn.status === "signed_in" && new Date(signIn.expires_at).getTime() > now.getTime();
}

export function signInMessage(reason: string | null | undefined): string | null {
  if (!reason) return null;
  return SIGN_IN_MESSAGES[reason] ?? "The sign-in did not work. Start again from Connected accounts.";
}

/**
 * Where a platform sign-in started on another page of the brand (the guided setup) sends the
 * person back: only a same-site path under this brand, never Connected accounts itself
 * (that link is always there).
 */
export function signInReturn(
  back: string | null | undefined,
  org: string,
  brand: string,
): { href: string; label: string } | null {
  if (!back) return null;
  const path = safeReturnTo(back);
  const root = `/o/${org}/b/${brand}/`;
  if (!path.startsWith(root)) return null;
  const page = path.slice(root.length).split(/[/?#]/)[0] ?? "";
  if (!page || page === "integrations") return null;
  return { href: path, label: page === "setup" ? "Back to setup" : "Back to where you were" };
}

/** An account's last problem in words, or none once it was disconnected on purpose. */
export function lastProblem(a: { status: string; last_error?: string | null }): string | null {
  if (a.status === "revoked" || !a.last_error) return null;
  // Written by the API before it said this in words.
  if (a.last_error === "credential expired; reconnect the account") return "The sign-in expired. Reconnect the account.";
  return a.last_error;
}

/** What the Disconnect button asks first: what stops, and how it comes back. */
export function disconnectQuestion(name: string, provider: string | null): string {
  const back = provider
    ? `To connect it again, you sign in with ${provider} again.`
    : "You can connect it again later.";
  return `Disconnect "${name}"? Your AI team stops reading its numbers and can no longer post to it. ${back}`;
}

/** An account's status in words. */
const STATUS_LABEL: Record<string, string> = {
  connected: "Connected",
  expired: "Sign-in expired",
  error: "Problem",
  revoked: "Disconnected",
};

export const statusLabel = (status: string): string => STATUS_LABEL[status] ?? status.replaceAll("_", " ");

export function statusTone(status: string): Tone {
  if (status === "connected") return "success";
  if (status === "expired") return "warning";
  if (status === "error") return "danger";
  return "neutral";
}

const plural = (n: number, one: string, many: string): string => `${count(n)} ${n === 1 ? one : many}`;

/** What a sync run did, in words. */
export function syncSummary(
  run: { created: boolean; written: number; unchanged: number; comments_new?: number; reviews_new?: number },
  resource?: string,
): string {
  if (resource === "post_comments") {
    if (!run.created) return "Already synced: the platform returned exactly the same comments as last time.";
    return `Synced: read ${plural(run.comments_new ?? 0, "new comment", "new comments")} into Comments & messages.`;
  }
  if (resource === "message_templates") {
    // Templates and Meta's review are kept on the WhatsApp page, not as numbers.
    if (!run.created) return "Already synced: WhatsApp returned the same templates and reviews as last time.";
    return "Synced: read the templates and Meta's review from WhatsApp.";
  }
  if (resource === "messages" && !run.created) {
    return "Already synced: WhatsApp returned the same customer messages and delivery updates as last time.";
  }
  if (!run.created) return "Already synced: the platform returned exactly the same numbers as last time.";
  // Messages (WhatsApp) and reviews are kept in the Inbox, not as numbers: say how many came in.
  const kept: string[] = [];
  if (resource === "messages") {
    // The same read brings what became of the broadcasts' messages.
    kept.push(
      `read ${plural(run.comments_new ?? 0, "new customer message", "new customer messages")} into the Inbox, and the delivery updates for your broadcasts`,
    );
  } else if ((run.comments_new ?? 0) > 0) {
    kept.push(`read ${plural(run.comments_new ?? 0, "new message", "new messages")} into the Inbox`);
  }
  if (resource === "reviews" || (run.reviews_new ?? 0) > 0) {
    kept.push(`read ${plural(run.reviews_new ?? 0, "new review", "new reviews")}`);
  }
  if (kept.length && run.written === 0 && run.unchanged === 0) return `Synced: ${kept.join("; ")}.`;
  const parts = [...kept, `stored ${plural(run.written, "new or changed number", "new or changed numbers")}`];
  if (run.unchanged > 0) parts.push(`${plural(run.unchanged, "number was", "numbers were")} unchanged`);
  const text = parts.join("; ");
  return `Synced: ${text}.`;
}

/** What a platform's channel key means, for people ("organic_search" → "Google search"). */
const CHANNEL_NAMES: Record<string, string> = {
  simulated: "Practice social account",
  organic_search: "Google search",
  meta_ads: "Meta ads",
  google_ads: "Google Ads",
  google_business: "Google Business Profile",
  google_play: "Google Play",
  app_store: "App Store",
  crm: "CRM",
  whatsapp: "WhatsApp",
  website: "Website",
  email: "Email",
  instagram: "Instagram",
  facebook: "Facebook",
  linkedin: "LinkedIn",
  x: "X",
  youtube: "YouTube",
  mastodon: "Mastodon",
  bluesky: "Bluesky",
  telegram: "Telegram",
  viber: "Viber",
  line: "LINE",
  discord: "Discord",
  reddit: "Reddit",
};

export function channelName(channel: string): string {
  const named = CHANNEL_NAMES[channel];
  if (named) return named;
  const words = channel.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** What each kind of data a sync reads is called (connector `sync_resources`). */
const RESOURCE_NAMES: Record<string, string> = {
  daily_metrics: "Daily numbers",
  daily_account: "Daily account numbers",
  daily_search: "Daily search numbers",
  daily_traffic: "Daily visits",
  daily_page: "Daily page numbers",
  page_search: "Search numbers by page",
  page_traffic: "Visits by page",
  search_queries: "Search terms",
  search_query_pages: "Search terms by page",
  trending_audio: "Trending audio",
  field_vitals: "Page speed (Core Web Vitals)",
  post_metrics: "Post numbers",
  post_comments: "Comments",
  reply_metrics: "Reply numbers",
  reviews: "Reviews",
  message_templates: "Templates and Meta's review",
  messages: "Customer messages and delivery updates",
  email_events: "Email deliveries and bounces",
  campaign_spend: "Campaign spend",
};

export function resourceName(resource: string): string {
  const named = RESOURCE_NAMES[resource];
  if (named) return named;
  const words = resource.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** One line on what a platform reads: its channel and, when it reads any, how many numbers. */
export function readsLine(c: { channel: string; metrics: readonly string[] }): string {
  const name = channelName(c.channel);
  return c.metrics.length ? `${name} · ${plural(c.metrics.length, "kind of number", "kinds of numbers")}` : name;
}

/** What "Connect all" did: the accounts it connected and those that already were. */
export function connectAllText(connected: readonly string[], already: readonly string[]): string {
  const parts: string[] = [];
  if (connected.length === 1) parts.push(`Connected ${connected[0]}.`);
  else if (connected.length > 1) parts.push(`Connected ${connected.length} accounts: ${connected.join(", ")}.`);
  if (already.length) parts.push(`${already.join(", ")} ${already.length === 1 ? "was" : "were"} already connected.`);
  return parts.join(" ") || "Nothing to connect.";
}

/**
 * What is wrong with a sync's dates, or null: a sync cannot end before it starts, and the
 * platform has no numbers for days still to come (w1 #8). ISO dates compare as text.
 */
export function syncWindowError(start: string, end: string, today: string): string | null {
  if (start && end && end < start) return "The end date is before the start date.";
  if (start && start > today) return "The start date is still to come. Pick a day up to today.";
  return null;
}

/** A label inside a sentence: "Your Bluesky handle" → "your Bluesky handle"; "API token" stays. */
const midSentence = (label: string): string => (/^[A-Z][a-z]/.test(label) ? label.charAt(0).toLowerCase() + label.slice(1) : label);

/** What a token form says when the platform's fields do not look right, naming them by their labels. */
export function fieldsInvalidMessage(labels: readonly string[], platform: string): string {
  const named = labels.map(midSentence);
  const list = named.length > 1 ? `${named.slice(0, -1).join(", ")} and ${named.at(-1)}` : (named[0] ?? "");
  return named.length > 1
    ? `Check ${list}: they do not look like what ${platform} shows. Copy them again from ${platform}'s settings.`
    : `Check ${list}: it does not look like what ${platform} shows. Copy it again from ${platform}'s settings.`;
}
// Resources that happen now (WhatsApp customers' messages, delivery updates, Meta's review):
// their sync reads up to today, as the scheduled one does. Numbers are read for complete days.
const LIVE_RESOURCES: ReadonlySet<string> = new Set(["messages", "message_templates"]);

/**
 * The days "Sync numbers" starts on: the last 30 complete days, or, for an account whose data
 * happens now (WhatsApp), the last 30 days up to and including `today` (the brand's date), so
 * pressing "Sync now" brings in today's messages and STOPs.
 */
export function syncWindow(resources: readonly string[], now: Date, today: string): { start: string; end: string } {
  if (!resources.some((r) => LIVE_RESOURCES.has(r))) return defaultWindow(now);
  const after = new Date(`${today}T00:00:00Z`);
  after.setUTCDate(after.getUTCDate() + 1);
  return defaultWindow(after);
}

