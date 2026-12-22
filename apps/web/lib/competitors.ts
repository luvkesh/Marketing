/**
 * Competitors (Plan > Competitors): words for watching a competitor's page, Instagram or ads.
 */

/**
 * The hint under "Page address": the chosen competitor's own sites (at most three), since a
 * page on another competitor's site is refused. Null when the competitor has no site saved.
 */
export function watchHint(domains: readonly string[]): string | null {
  const sites = [...new Set(domains)];
  if (sites.length === 0) return null;
  const more = sites.length > 3 ? ` or another of their ${sites.length} sites` : "";
  return `A page on ${sites.slice(0, 3).join(", ")}${more}.`;
}
