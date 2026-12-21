import type { Tone } from "@mos/ui";
import { count } from "@/lib/numbers";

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

/** Platforms connected by typing an account ID. Those reached with a sign-in are connected
 * from the sign-in page instead, which lists the accounts the sign-in can read; those reached
 * with a pasted token from the token form (`tokenConnectable`); and Core Web Vitals services
 * from the site they read (its domain is the account). */
export function directlyConnectable<
  T extends { connectable: boolean; sign_in: string | null; web_vitals?: boolean; token_sign_in?: unknown },
>(connectors: T[]): T[] {
  return connectors.filter((c) => c.connectable && c.sign_in === null && !c.web_vitals && !c.token_sign_in);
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
};

/** Whether accounts can still be connected from a sign-in. */
export function signInOpen(signIn: { status: string; expires_at: string }, now: Date): boolean {
  return signIn.status === "signed_in" && new Date(signIn.expires_at).getTime() > now.getTime();
}

export function signInMessage(reason: string | null | undefined): string | null {
  if (!reason) return null;
  return SIGN_IN_MESSAGES[reason] ?? "The sign-in did not work. Start again from Connected accounts.";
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
    return `Synced: read ${plural(run.comments_new ?? 0, "new comment", "new comments")} into Community.`;
  }
  if (!run.created) return "Already synced: the platform returned exactly the same numbers as last time.";
  // Messages (WhatsApp) and reviews are kept in the Inbox, not as numbers: say how many came in.
  const kept: string[] = [];
  if (resource === "messages" || (run.comments_new ?? 0) > 0) {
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
