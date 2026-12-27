import type { NavItem } from "./nav";

/** The request header the proxy sets with the path asked for (proxy.ts). */
export const PATH_HEADER = "x-mos-path";
/** The request header the proxy sets with the path and query asked for, to come back to after a sign-in. */
export const URL_HEADER = "x-mos-url";

const words = (segment: string) => {
  const spaced = segment.replaceAll("-", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
};

/**
 * Pages under another with a heading of their own: the tab says that heading and its
 * parent's name ("Roles and rights · Team"), as the page does.
 */
const SUBPAGES: Record<string, string> = {
  "analytics/hero-posts": "Posts doing better than usual",
  "assets/stock": "Free photos, videos and sounds",
  "calendar/plans": "Monthly plans",
  "opportunities/suggestions": "Ideas from the AI",
  "research/questions": "Questions for the AI researcher",
  "research/search-queries": "Search queries",
  "research/website": "Our website",
  "studio/photo": "Snap a photo",
  "studio/publishing": "Publishing",
  "team/roles": "Roles and rights",
  "videos/people": "People in your videos",
  "whatsapp/broadcasts": "WhatsApp broadcasts",
};

/**
 * The browser tab's title for a page of a brand: the page's name in the menu, so tabs,
 * history and bookmarks say "Calendar" instead of repeating the product's tagline. A page
 * under another (an entry of the calendar) carries its parent's name, after its own heading
 * when it has one; a page outside the menu is named by its address.
 */
export function pageTitle(pathname: string, items: readonly Pick<NavItem, "segment" | "label">[]): string | null {
  const parts = /^\/o\/[^/]+\/b\/[^/]+\/([a-z0-9-]+)((?:\/[^/]+)*)\/?$/.exec(pathname);
  const segment = parts?.[1];
  if (!segment) return null;
  const parent = items.find((item) => item.segment === segment)?.label ?? words(segment);
  const sub = SUBPAGES[`${segment}${parts[2] ?? ""}`];
  return sub ? `${sub} · ${parent}` : parent;
}

/**
 * The browser tab's title for one record of a section ("Revenue growth · Goals"), so the
 * list and each record it opens are told apart in tabs and history. Without a name, the
 * section's name alone, as before.
 */
export function recordTitle(
  name: string | null | undefined,
  segment: string,
  items: readonly Pick<NavItem, "segment" | "label">[],
): string {
  const section = items.find((item) => item.segment === segment)?.label ?? words(segment);
  const named = name?.trim();
  return named ? `${named} · ${section}` : section;
}
