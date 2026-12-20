import type { Schemas } from "@mos/api-client";

/** Tracked links and the brand's link page (backlog P.1.5). */
export type TrackedLink = Schemas["TrackedLinkOut"];

export const MAX_ON_LINK_PAGE = 12;

/**
 * A web address as typed, made ready for the API: "example.com/offer" becomes
 * "https://example.com/offer". Null when it cannot be a public HTTPS page: the API checks
 * again and has the last word.
 */
export function cleanAddress(value: string): string | null {
  const typed = value.trim();
  if (typed === "" || /\s/.test(typed)) return null;
  const withScheme = /^[a-z][a-z0-9+.-]*:/i.test(typed) ? typed : `https://${typed}`;
  let url: URL;
  try {
    url = new URL(withScheme);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" || url.username !== "" || url.password !== "") return null;
  if (!url.hostname.includes(".") || (url.port !== "" && url.port !== "443")) return null;
  return url.toString();
}

/** The address without "https://" and without the values we add, for a list row. */
export function shortAddress(value: string): string {
  try {
    const url = new URL(value);
    const path = url.pathname === "/" ? "" : url.pathname;
    return `${url.hostname}${path}`;
  } catch {
    return value;
  }
}
