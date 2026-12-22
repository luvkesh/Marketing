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
 * The browser tab's title for a page of a brand: the page's name in the menu, so tabs,
 * history and bookmarks say "Calendar" instead of repeating the product's tagline. A page
 * under another (an entry of the calendar) carries its parent's name; a page outside the
 * menu is named by its address.
 */
export function pageTitle(pathname: string, items: readonly Pick<NavItem, "segment" | "label">[]): string | null {
  const segment = /^\/o\/[^/]+\/b\/[^/]+\/([a-z0-9-]+)/.exec(pathname)?.[1];
  if (!segment) return null;
  return items.find((item) => item.segment === segment)?.label ?? words(segment);
}
