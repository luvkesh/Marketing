import { domainToUnicode } from "node:url";

/**
 * A site's address as people write it: https://जयपुर.भारत, not https://xn--81b2aof8f.xn--h2brj9c.
 * The API keeps the ASCII (punycode) form; this is for display only, on the server.
 */
export function siteAddress(url: string): string {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return url;
  }
  if (!parsed.hostname.split(".").some((label) => label.startsWith("xn--"))) return url;
  const host = domainToUnicode(parsed.hostname);
  if (!host) return url;
  return url.replace(parsed.hostname, host);
}
