/**
 * The app's 3D pictures (Microsoft Fluent Emoji, MIT; see public/art/3d/README.md):
 * which picture each menu group, page and setup step shows. Pictures are decoration
 * only (alt=""), so nothing here carries meaning a screen reader would miss.
 */
import type { NavIcon } from "@/lib/nav";

export const ART = [
  "alarm-clock",
  "artist-palette",
  "bell",
  "books",
  "bullseye",
  "busts-in-silhouette",
  "chart-increasing",
  "check-mark-button",
  "clipboard",
  "coin",
  "compass",
  "diya-lamp",
  "electric-plug",
  "envelope",
  "fire",
  "framed-picture",
  "gear",
  "globe-with-meridians",
  "handshake",
  "house",
  "inbox-tray",
  "left-speech-bubble",
  "light-bulb",
  "loudspeaker",
  "magnet",
  "magnifying-glass-tilted-left",
  "megaphone",
  "mobile-phone",
  "money-bag",
  "movie-camera",
  "office-building",
  "package",
  "paintbrush",
  "party-popper",
  "pause-button",
  "receipt",
  "robot",
  "rocket",
  "scroll",
  "seedling",
  "shield",
  "shopping-bags",
  "sparkles",
  "speech-balloon",
  "spiral-calendar",
  "star",
  "telescope",
  "test-tube",
] as const;

export type ArtName = (typeof ART)[number];

/** Menu pictures; these alone also come in the small size (public/art/3d/sm). */
export const NAV_ART: Record<NavIcon, ArtName> = {
  home: "house",
  approvals: "inbox-tray",
  ask: "sparkles",
  plan: "bullseye",
  create: "artist-palette",
  reach: "megaphone",
  results: "chart-increasing",
  business: "office-building",
  controls: "shield",
  settings: "gear",
};

/** The picture beside each brand page's title and in its empty states, by first path segment. */
export const PAGE_ART: Record<string, ArtName> = {
  home: "rocket",
  approvals: "inbox-tray",
  ask: "sparkles",
  setup: "seedling",
  palette: "artist-palette",

  objectives: "bullseye",
  opportunities: "light-bulb",
  strategy: "compass",
  campaigns: "rocket",
  calendar: "spiral-calendar",
  competitors: "telescope",
  schedules: "alarm-clock",
  festivals: "diya-lamp",

  studio: "artist-palette",
  trends: "fire",
  assets: "framed-picture",
  research: "magnifying-glass-tilted-left",
  knowledge: "books",

  website: "globe-with-meridians",
  "page-tests": "test-tube",
  community: "speech-balloon",
  conversations: "left-speech-bubble",
  reviews: "star",
  email: "envelope",
  whatsapp: "mobile-phone",
  creators: "movie-camera",
  ads: "megaphone",
  contacts: "busts-in-silhouette",
  leads: "magnet",

  analytics: "chart-increasing",
  reports: "clipboard",
  sales: "shopping-bags",
  money: "money-bag",
  voice: "loudspeaker",
  budgets: "coin",
  costs: "receipt",

  company: "office-building",
  catalog: "package",
  audiences: "busts-in-silhouette",
  guidelines: "paintbrush",
  claims: "check-mark-button",

  autonomy: "robot",
  pauses: "pause-button",
  policies: "scroll",
  workflows: "check-mark-button",
  workforce: "robot",

  integrations: "electric-plug",
  team: "handshake",
  alerts: "bell",
  preferences: "gear",
  export: "package",
  audit: "scroll",
};

/** Setup steps; a step added later falls back to sparkles. */
export const STEP_ART: Record<string, ArtName> = {
  business: "office-building",
  website: "globe-with-meridians",
  goals: "bullseye",
  competitors: "telescope",
  ads: "megaphone",
  accounts: "electric-plug",
  done: "party-popper",
};

/** Quick goals on the setup step, by their name. */
export const GOAL_ART: Record<string, ArtName> = {
  "More sales": "shopping-bags",
  "More enquiries": "speech-balloon",
  "More website visitors": "globe-with-meridians",
  "Get better known": "megaphone",
  "Show up in Google search": "magnifying-glass-tilted-left",
  "Keep customers coming back": "handshake",
  "Launch something new": "rocket",
};

export function artSrc(name: ArtName, small = false): string {
  return `/art/3d/${small ? "sm/" : ""}${name}.webp`;
}

/** The CSS value the app shell sets as --page-art for a page, or undefined for none. */
export function pageArtUrl(segment: string | undefined): string | undefined {
  const name = segment ? PAGE_ART[segment] : undefined;
  return name ? `url("${artSrc(name)}")` : undefined;
}
