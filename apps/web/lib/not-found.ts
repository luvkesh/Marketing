import type { NavItem } from "@/lib/nav";

/**
 * Where a brand's not-found page leads: Home, and the list the missing record belongs to
 * ("Back to Ads" for /ads/abc) when the address is under a page of the menu.
 */
export function notFoundLinks(
  pathname: string,
  items: readonly Pick<NavItem, "segment" | "label">[],
): { home: string; section: { href: string; label: string } | null } | null {
  const match = /^(\/o\/[^/]+\/b\/[^/]+)(?:\/([^/]+)(\/.+)?)?/.exec(pathname);
  if (!match?.[1]) return null;
  const base = match[1];
  const item = items.find((i) => i.segment === match[2]);
  const deeper = Boolean(match[3]);
  return {
    home: `${base}/home`,
    section: item && deeper && item.segment !== "home" ? { href: `${base}/${item.segment}`, label: item.label } : null,
  };
}
