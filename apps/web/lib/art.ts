/**
 * The app's icons: our own gold and emerald 3D set (public/art/icons, see its README).
 * Which icon each menu group, page, setup step and quick goal shows. Icons are decoration only (alt=""), so nothing here carries
 * meaning a screen reader would miss.
 */
import type { CSSProperties } from "react";

import { type ChannelKey, channelLogoDataUrl } from "@/lib/channel-brands";
import type { NavIcon } from "@/lib/nav";

export const ART = [
  "ai-team",
  "alarm-clock",
  "archive",
  "badge-check",
  "banknote-arrow-up",
  "bell",
  "binoculars",
  "bot",
  "building",
  "calendar",
  "chief-mo",
  "chart-column",
  "circle-pause",
  "clapperboard",
  "clipboard-list",
  "coins",
  "compass",
  "contact",
  "flame",
  "flask-conical",
  "gift",
  "globe",
  "handshake",
  "history",
  "hourglass",
  "house",
  "images",
  "inbox",
  "key",
  "library",
  "lightbulb",
  "list-checks",
  "magnet",
  "mail",
  "megaphone",
  "message-circle",
  "message-quote",
  "messages-square",
  "notebook-pen",
  "package",
  "paintbrush",
  "palette",
  "party-popper",
  "plug",
  "receipt",
  "rocket",
  "scroll-text",
  "search",
  "settings",
  "shield-check",
  "shopping-bag",
  "smartphone",
  "sparkles",
  "sprout",
  "star",
  "target",
  "trending-up",
  "users",
  "wallet",
] as const;

export type ArtName = (typeof ART)[number];

/** Menu icons; these alone also come in the 64 px menu size (public/art/icons/sm). */
export const NAV_ART: Record<NavIcon, ArtName> = {
  home: "house",
  daily: "scroll-text",
  approvals: "badge-check",
  ask: "chief-mo",
  academy: "library",
  plan: "target",
  create: "palette",
  reach: "megaphone",
  results: "trending-up",
  business: "building",
  controls: "shield-check",
  settings: "settings",
};

/** The icon beside each brand page's title and in its empty states, by first path segment. */
export const PAGE_ART: Record<string, ArtName> = {
  home: "house",
  daily: "scroll-text",
  approvals: "badge-check",
  ask: "chief-mo",
  academy: "library",
  setup: "sprout",
  palette: "palette",

  "how-it-works": "globe",
  objectives: "target",
  opportunities: "lightbulb",
  strategy: "compass",
  campaigns: "rocket",
  calendar: "calendar",
  competitors: "binoculars",
  schedules: "alarm-clock",
  festivals: "gift",

  studio: "palette",
  videos: "clapperboard",
  clips: "sparkles",
  trends: "flame",
  radar: "rocket",
  assets: "images",
  "fan-photos": "star",
  research: "search",
  knowledge: "library",

  website: "palette",
  "tracked-links": "compass",
  quizzes: "clipboard-list",
  giveaways: "gift",
  "ai-search": "bot",
  "page-tests": "flask-conical",
  inbox: "inbox",
  community: "messages-square",
  conversations: "message-circle",
  reviews: "star",
  "review-magnet": "magnet",
  "praise-posts": "message-quote",
  listing: "building", // PAGE_BRAND shows Google's logo instead
  "map-grid": "target",
  email: "mail",
  // Shown only where the brand's logo cannot be (PAGE_BRAND below gives WhatsApp its own logo).
  whatsapp: "messages-square",
  creators: "clapperboard",
  "team-sharing": "megaphone",
  ads: "megaphone",
  contacts: "contact",
  leads: "magnet",

  analytics: "trending-up",
  reports: "clipboard-list",
  sales: "shopping-bag",
  money: "wallet",
  "payment-links": "banknote-arrow-up",
  voice: "message-quote",
  budgets: "coins",
  costs: "receipt",

  company: "building",
  catalog: "package",
  languages: "globe",
  audiences: "users",
  guidelines: "paintbrush",
  claims: "badge-check",

  autonomy: "bot",
  pauses: "circle-pause",
  policies: "scroll-text",
  workflows: "list-checks",
  workforce: "ai-team",

  integrations: "plug",
  team: "handshake",
  alerts: "bell",
  preferences: "settings",
  plan: "chart-column",
  export: "archive",
  audit: "history",
};

/**
 * Pages about one brand's product: the menu, the page title and its empty states show that
 * brand's official logo (lib/channel-brands.ts) instead of a 3D picture (owner, 2026-12-21:
 * "use the official WhatsApp logo everywhere where it's relevant").
 */
export const PAGE_BRAND: Partial<Record<string, ChannelKey>> = {
  whatsapp: "whatsapp",
  // The Google listing page is the brand's Google Business Profile.
  listing: "google",
};

/** Setup steps; a step added later falls back to sparkles. */
export const STEP_ART: Record<string, ArtName> = {
  start: "sparkles",
  business: "building",
  website: "palette",
  goals: "target",
  competitors: "binoculars",
  ads: "megaphone",
  accounts: "plug",
  done: "party-popper",
};

/** Quick goals on the setup step, by their name. */
export const GOAL_ART: Record<string, ArtName> = {
  "More sales": "shopping-bag",
  "More enquiries": "messages-square",
  "More website visitors": "globe",
  "Get better known": "megaphone",
  "Show up in Google search": "search",
  "Keep customers coming back": "handshake",
  "Launch something new": "rocket",
};

/** The picture on each "what should the rule check" tile (AI controls, rules). */
export const CONDITION_ART: Record<string, ArtName> = {
  contains_terms: "message-quote",
  cost_above: "coins",
  outside_hours: "alarm-clock",
  number_above: "chart-column",
};

/** The picture on each AI permission level's tile (AI controls, AI permissions). */
export const LEVEL_ART: Record<number, ArtName> = {
  1: "lightbulb",
  2: "notebook-pen",
  3: "handshake",
  4: "bot",
  5: "rocket",
};

/** The picture beside each action the AI may ask for (AI permissions), by its key. */
export const ACTION_ART: Record<string, ArtName> = {
  "content.publish": "megaphone",
  "content.edit_published": "notebook-pen",
  "content.delete": "archive",
  "content.listing_post": "building",
  "content.listing_hours": "alarm-clock",
  "content.listing_photo": "images",
  "community.reply": "message-circle",
  "community.message_reply": "messages-square",
  "community.hide_comment": "shield-check",
  "community.review_reply": "star",
  "community.external_reply": "messages-square",
  "email.send": "mail",
  "email.test_send": "mail",
  "email.approval_digest": "inbox",
  "whatsapp.broadcast": "smartphone",
  "whatsapp.template_submit": "badge-check",
  "whatsapp.reply": "message-quote",
  "website.content_update": "paintbrush",
  "website.publish_new_page": "globe",
  "website.sitemap_submit": "search",
  "website.indexnow_notify": "bell",
  "ads.create_campaign": "rocket",
  "ads.pause": "circle-pause",
  "ads.resume": "trending-up",
  "ads.budget_change": "coins",
  "ads.creative_swap": "palette",
  "ads.audience_change": "users",
  "experiment.start": "flask-conical",
  "strategy.revise": "compass",
  "calendar.revise_future": "calendar",
  "calendar.plan_month": "calendar",
  "integration.connect": "plug",
  "integration.revoke": "key",
  "integration.crm_sync": "contact",
};

/** The brand whose official logo an action shows in place of its picture, by the action's key. */
export function actionBrand(key: string): ChannelKey | null {
  return key.startsWith("whatsapp.") ? "whatsapp" : null;
}

/** An action's picture; an action added later shows sparkles. */
export const actionArt = (key: string): ArtName => ACTION_ART[key] ?? "sparkles";

/** The picture on each quality check of a draft or a site change, by the check's key. */
export const CHECK_ART: Record<string, ArtName> = {
  prohibited_terms: "shield-check",
  claims_usable: "badge-check",
  figures_from_claims: "chart-column",
  format_limits: "clipboard-list",
  assets_usable: "images",
  disclosures_present: "scroll-text",
  licences_valid: "key",
  text_contrast: "palette",
  logo_present: "star",
  adaptation_mode: "messages-square",
  brand_fit: "paintbrush",
  html_allowed: "notebook-pen",
  links_safe: "plug",
  one_h1: "list-checks",
  images_alt: "images",
  canonical_same_site: "globe",
  meta_lengths: "search",
  not_near_duplicate: "library",
  not_cannibalizing: "target",
  trend_quota: "flame",
};

/** A check's picture: the AI review shows sparkles; an unknown check shows a tick list. */
export function checkArt(check: { check: string; verdict?: string | null }): ArtName {
  if (check.verdict) return check.check === "d5.content_critic" ? "notebook-pen" : "sparkles";
  return CHECK_ART[check.check] ?? "list-checks";
}

/** The picture on each "how often" pill of a scheduled task. */
export const CADENCE_ART: Record<string, ArtName> = {
  daily: "alarm-clock",
  weekly: "calendar",
  monthly: "history",
};

export function artSrc(name: ArtName, small = false): string {
  return `/art/icons/${small ? "sm/" : ""}${name}.webp`;
}

/**
 * For a page outside the app shell (the platform admin area): the `--page-art` custom property
 * that shows `name` beside its PageHeader title and in its empty states (css/app.css). Put it on
 * an element that also carries `data-page-art`.
 */
export function pageArtStyle(name: ArtName): CSSProperties {
  return { "--page-art": `url("${artSrc(name)}")` } as CSSProperties;
}

/** The CSS value the app shell sets as --page-art for a page, or undefined for none. */
export function pageArtUrl(segment: string | undefined): string | undefined {
  const brand = segment ? PAGE_BRAND[segment] : undefined;
  const logo = brand ? channelLogoDataUrl(brand) : null;
  if (logo) return `url("${logo}")`;
  const name = segment ? PAGE_ART[segment] : undefined;
  return name ? `url("${artSrc(name)}")` : undefined;
}
